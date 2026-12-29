"""The HTTP and WebSocket endpoints of the Mac backend (CONTRACT.md, "Commands")."""
import asyncio
import base64
import binascii
from contextlib import asynccontextmanager
import json
import logging
import os
from pathlib import Path
import re

from agent.drone import DroneClient
from agent.manager import Busy as AgentBusy, MissionManager
from agent.model import LocalModel
from contracts import agent as agent_api, gateway as api
from dotenv import load_dotenv
from pydantic import BaseModel, ValidationError
from starlette.applications import Starlette
from starlette.middleware import Middleware
from starlette.middleware.cors import CORSMiddleware
from starlette.responses import JSONResponse, Response
from starlette.routing import Route, WebSocketRoute
from starlette.websockets import WebSocketDisconnect
import uvicorn

from .chase import hover_over_car
from .companion import CompanionClient
from .drone import DroneController
from .mission import Busy, Interrupted, MissionControl, now_ms
from .planner import parse_command
from .search import confirm_candidate, search_area
from .vision import ask_vision, BadQuestion

log = logging.getLogger('gateway')

BODY_LIMIT = 100 * 1024
PHOTO_LIMIT = 15 * 1024 * 1024
TELEMETRY_EVERY_S = 0.5
MEASURE_PITCHES = (None, -5, -15)  # as it points now, then until the whole tree is in view; the camera sees 36 degrees of height


# Typed instead of pressed; these never wait for the model.
AT_ONCE = [('stop', re.compile(r'(please )?(stop|halt|freeze)( now| it| please)?', re.I)),
           ('rtl', re.compile(r'(please )?((come|go|fly|return) (back|home|back home|to launch)|return)( now| please)?', re.I))]


class Refused(Exception):
    """An answer other than 200, with its reason."""

    def __init__(self, status, reason):
        super().__init__(reason)
        self.status = status


# --- Steps of a mission ---------------------------------------------------------------------

async def measure_target(tools, target):
    """Measure the target ahead once any climb has finished."""
    await tools.drone.wait_for_climb()
    for pitch in MEASURE_PITCHES:
        if pitch is not None:
            await tools.drone.point_gimbal(pitch, 0)
            await asyncio.sleep(1.5)
        try:
            m = await tools.companion.measure(5)
            break
        except RuntimeError as error:
            problem = error
    else:
        raise problem
    return {'status': 'TARGET_MEASURED', 'target': target, 'estimatedHeightMeters': m['estimated_height_meters'],
            'distanceMeters': m.get('distance_meters'), 'confidence': m.get('confidence')}


async def land_on_pad(tools):
    """Land on the marked pad, but only if the downward camera can see it. Otherwise keep hovering."""
    await tools.drone.wait_for_climb()
    pad = await tools.companion.find_pad()
    result = await tools.drone.precision_land()
    return {**result, 'padNorthMeters': pad['north_meters'], 'padEastMeters': pad['east_meters']}


def or_else(value, default):
    return default if value is None else value


# What each step does. The names up to landOnPad are the language model's tools.
STEPS = {
    'takeoff': lambda t, a: t.drone.takeoff(a.get('altitude') or 5),
    'land': lambda t, a: t.drone.land(),
    'flyTo': lambda t, a: t.drone.fly_to(a['latitude'], a['longitude'], or_else(a.get('altitude'), 5)),
    'returnToLaunch': lambda t, a: t.drone.return_to_launch(),
    'searchArea': lambda t, a: search_area(
        t.drone, t.companion, ask_vision, target=a.get('target'), colour=a.get('colour'), area=a.get('area'),
        altitude=a.get('altitude'), look=a.get('look'), pitch_deg=a.get('pitchDeg'), on_progress=t.on_progress, service=t.service),
    'hoverOverCar': lambda t, a: hover_over_car(
        t.drone, t.companion, or_else(a.get('altitude'), 5), a.get('followSeconds') or 0),
    'landOnPad': lambda t, a: land_on_pad(t),
    'measureTarget': lambda t, a: measure_target(t, a.get('target_object') or 'tree'),
    'goToCandidate': lambda t, a: confirm_candidate(t.drone, t.companion, a['id'], a['altitude'], t.candidates),
}


async def execute(step, tools):
    log.info('step %s %s', step.tool, step.args)
    return await STEPS[step.tool](tools, step.args)


# --- Requests and answers -------------------------------------------------------------------

async def read[M: BaseModel](request, model: type[M], refusal=None, limit=BODY_LIMIT) -> M:
    """The request's JSON as `model`. `refusal` replaces the reason given when a field is wrong."""
    data = b''
    async for chunk in request.stream():
        data += chunk
        if len(data) > limit:
            raise Refused(413, f'the request is larger than {limit // 1024} kB')
    is_json = request.headers.get('content-type', '').partition(';')[0].strip().lower() == 'application/json'
    try:
        return model.model_validate(json.loads(data) if data and is_json else {})
    except ValidationError as error:
        first = error.errors()[0]
        raise Refused(400, refusal or f"{'.'.join(map(str, first['loc'])) or 'body'}: {first['msg']}") from None
    except ValueError:
        raise Refused(400, 'the request is not valid JSON') from None


def message(update: BaseModel):
    return update.model_dump_json()


def tidy(number):
    """5 rather than 5.0, for a sentence a person reads."""
    return int(number) if float(number).is_integer() else number


def given(**args):
    return {k: v for k, v in args.items() if v is not None}


class Gateway:

    def __init__(self, drone, companion, agent, service=None):
        self.drone = drone
        self.companion = companion
        self.start = None  # latitude and longitude of the last place it stood with the motors off
        self.agent = agent(on_message=self.tell_agent_news, come_home=drone.return_to_launch, home=lambda: self.start)
        self.missions = MissionControl(drone, companion, on_change=self.tell_everyone, service=service)
        self.listeners = set()  # one queue of messages for each open WebSocket

    # Flying -----------------------------------------------------------------------------------
    async def run(self, prompt, plan):
        if self.agent.busy:
            raise Refused(409, 'The drone is busy with another task. Stop it first.')
        try:
            return await self.missions.run(prompt, plan, execute)
        except (Busy, Interrupted) as error:
            raise Refused(409, str(error)) from None

    async def fly(self, prompt, tool, **args):
        """Run one step as a mission of its own, for the endpoints that fly the drone directly."""
        async def plan():
            return [{'tool': tool, 'args': args}]
        _, results = await self.run(prompt, plan)
        return JSONResponse(results[0])

    async def take_over(self, reason, command):
        """The operator's own command: ends whatever is running and goes first."""
        await self.agent.stop(reason)
        return JSONResponse(await self.missions.take_over(reason, command))

    async def takeoff(self, request):
        altitude = tidy((await read(request, api.TakeoffRequest)).altitude or 5)
        return await self.fly(f'Take off to {altitude} m', 'takeoff', altitude=altitude)

    async def land(self, request):
        return await self.take_over('Landing: stopped by the operator', self.drone.land)

    async def rtl(self, request):
        return await self.take_over('Returning to launch: stopped by the operator', self.drone.return_to_launch)

    async def stop(self, request):
        return await self.take_over('Stopped by the operator', self.drone.hold)

    async def fly_to(self, request):
        to = await read(request, api.FlyToRequest, 'latitude and longitude are required')
        return await self.fly(f'Fly to {to.latitude}, {to.longitude}', 'flyTo', latitude=to.latitude,
                              longitude=to.longitude, altitude=or_else(to.altitude, 5), yaw=or_else(to.yaw, 0))

    async def measure(self, request):
        target = (await read(request, api.MeasureRequest)).target
        return await self.fly('Measure the target in view', 'measureTarget', **given(target_object=target))

    async def search(self, request):
        s = await read(request, api.SearchRequest)
        return await self.fly(f"Search for {s.target or s.colour or 'nothing'}", 'searchArea', **given(
            target=s.target, colour=s.colour, area=s.area and s.area.model_dump(), altitude=s.altitude, look=s.look,
            pitchDeg=s.pitch_deg))

    async def confirm(self, request):
        """Hover over a candidate the operator has looked at and confirmed."""
        c = await read(request, api.ConfirmRequest)
        return await self.fly(f'Hover above candidate {c.id}', 'goToCandidate', id=c.id, altitude=or_else(c.altitude, 6))

    async def hover_over_car(self, request):
        h = await read(request, api.HoverRequest)
        return await self.fly('Hover over the red car', 'hoverOverCar',
                              altitude=or_else(h.altitude, 5), followSeconds=or_else(h.followSeconds, 0))

    async def land_on_pad(self, request):
        return await self.fly('Land on the pad', 'landOnPad')

    async def dispatch(self, request):
        """A typed command, planned by the language model."""
        prompt = (await read(request, api.DispatchRequest, 'prompt is required')).prompt
        if not prompt:
            raise Refused(400, 'prompt is required')
        log.info('command: "%s"', prompt)
        actions, results = await self.run(prompt, lambda: parse_command(prompt))
        done = ', '.join(a['tool'] for a in actions)
        return JSONResponse({
            'success': True, 'message': f'Executed: {done}' if done else 'No actions recognised',
            'prompt': prompt, 'actions': actions, 'results': results})

    # Missions in words ------------------------------------------------------------------------
    async def at_once(self, text):
        """The answer to words that mean Stop or Return, else None."""
        for name, words in AT_ONCE:
            if words.fullmatch(text.strip(' .!')):
                return await getattr(self, name)(None)

    async def agent_mission(self, request):
        wanted = (await read(request, agent_api.MissionRequest, 'request is required')).request.strip()
        if not wanted:
            raise Refused(400, 'request is required')
        if not self.agent.busy and self.missions.busy:
            raise Refused(409, 'The drone is busy with another task. Stop it first.')
        if self.drone.state.isArmed and (done := await self.at_once(wanted)):
            return done
        if self.drone.is_connected and not self.drone.state.isArmed:
            self.start = self.drone.state.latitude, self.drone.state.longitude
        log.info('mission: "%s"', wanted)
        try:
            return JSONResponse((await self.agent.start(agent_api.MissionRequest(request=wanted))).model_dump(), status_code=202)
        except AgentBusy as error:
            raise Refused(409, str(error)) from None

    async def agent_reply(self, request):
        said = await read(request, agent_api.UserReply, 'id and text are required')
        if not said.text.strip():
            raise Refused(400, 'text is required')
        if self.agent.busy and not self.agent.answers_question(said.text) and (done := await self.at_once(said.text)):
            return done
        try:
            await self.agent.reply(said)
        except ValueError as error:
            raise Refused(409, str(error)) from None
        return JSONResponse({})

    async def agent_report(self, request):
        report = self.agent.report(request.path_params['id'])
        if not report:
            raise Refused(404, 'no such mission, or it is not over')
        return JSONResponse(report.model_dump())

    async def agent_photo(self, request):
        picture = self.agent.photo(request.path_params['name'])
        if not picture:
            raise Refused(404, 'no such picture')
        return Response(picture, media_type='image/jpeg')

    # Looking ----------------------------------------------------------------------------------
    async def health(self, request):
        return JSONResponse(api.Health(
            service='Drone Orchestration Backend', droneConnected=self.drone.is_connected).model_dump())

    async def connect(self, request):
        wait_ms = (await read(request, api.ConnectRequest)).timeoutMs or 10000
        await self.drone.connect()
        success = await self.drone.wait_for_vehicle(wait_ms / 1000)
        return JSONResponse({
            'success': success,
            'message': 'Connected to PX4 SITL' if success else 'Listening, but no vehicle heartbeat yet'})

    async def telemetry(self, request):
        return JSONResponse(self.drone.telemetry().model_dump())

    async def mission(self, request):
        return JSONResponse(self.missions.snapshot().model_dump())

    async def safety(self, request):
        """What the drone's own obstacle guard is doing (it holds the drone before it reaches a wall)."""
        try:
            return JSONResponse(await self.companion.guard())
        except Exception as error:
            raise Refused(502, f'Obstacle guard unreachable: {error}') from None

    async def candidates(self, request):
        try:
            return JSONResponse({'candidates': await self.companion.search_candidates()})
        except Exception as error:
            raise Refused(502, str(error)) from None

    async def candidate_frame(self, request):
        try:
            return Response(await self.companion.candidate_frame(request.path_params['id']), media_type='image/jpeg')
        except Exception as error:
            raise Refused(404, str(error)) from None

    async def gimbal(self, request):
        """Point the camera gimbal; pitch is negative below the horizon, yaw is from the nose."""
        to = await read(request, api.GimbalRequest, 'pitch and yaw must be numbers (degrees)')
        return JSONResponse(await self.drone.point_gimbal(to.pitch, to.yaw))

    async def video_offer(self, request):
        """The browser's WebRTC offer goes to the drone's video node; the video then flows straight
        from the drone's computer to the browser, not through this server."""
        offer = await read(request, api.VideoOffer, 'a WebRTC offer is required')
        try:
            return JSONResponse(await self.companion.video_offer(offer.model_dump(exclude_none=True)))
        except Exception as error:
            raise Refused(502, str(error)) from None

    async def ask(self, request):
        """Ask the vision model a yes/no question about a photo."""
        ask = await read(request, api.AskRequest, 'image (base64) and question are required', PHOTO_LIMIT)
        try:
            photo = base64.b64decode(re.sub(r'^data:image/\w+;base64,', '', ask.image))
        except (binascii.Error, ValueError):
            raise Refused(400, 'image must be base64') from None
        try:
            return JSONResponse(await ask_vision(photo, ask.question, ask.box))
        except BadQuestion as error:
            raise Refused(400, str(error)) from None
        except Exception as error:
            raise Refused(502, str(error)) from None

    # WebSocket --------------------------------------------------------------------------------
    def mission_update(self):
        return message(api.MissionUpdate(data=self.missions.snapshot(), timestamp=now_ms()))

    def tell_everyone(self, snapshot):
        if self.listeners:
            update = self.mission_update()
            for queue in self.listeners:
                queue.put_nowait(update)

    def tell_agent_news(self, news):
        for queue in self.listeners:
            queue.put_nowait(message(news))

    async def socket(self, ws):
        """Telemetry twice a second, and the mission on connecting and whenever it changes."""
        await ws.accept()
        log.info('dashboard connected')
        queue = asyncio.Queue()
        queue.put_nowait(message(api.Connected(message='Telemetry stream initialized')))
        queue.put_nowait(self.mission_update())
        for news in self.agent.current():
            queue.put_nowait(message(news))
        self.listeners.add(queue)

        async def send():
            while True:
                await ws.send_text(await queue.get())

        async def add_telemetry():
            while True:
                await asyncio.sleep(TELEMETRY_EVERY_S)
                queue.put_nowait(message(api.TelemetryUpdate(data=self.drone.telemetry(), timestamp=now_ms())))

        async def until_closed():
            while (await ws.receive())['type'] != 'websocket.disconnect':
                pass

        jobs = [asyncio.create_task(job()) for job in (send, add_telemetry, until_closed)]
        try:
            # Sending fails first when the browser vanishes without closing.
            await asyncio.wait(jobs, return_when=asyncio.FIRST_COMPLETED)
        finally:
            self.listeners.discard(queue)
            for job in jobs:
                job.cancel()
            for ended in await asyncio.gather(*jobs, return_exceptions=True):
                if isinstance(ended, Exception) and not isinstance(ended, (WebSocketDisconnect, RuntimeError)):
                    log.error('WebSocket: %r', ended)
            log.info('dashboard disconnected')

    def routes(self):
        def get(path, handler):
            return Route(path, handler, methods=['GET'])

        def post(path, handler):
            return Route(path, handler, methods=['POST'])

        return [
            get('/api/health', self.health),
            get('/api/drone/telemetry', self.telemetry),
            get('/api/drone/mission', self.mission),
            get('/api/drone/safety', self.safety),
            get('/api/drone/search/candidates', self.candidates),
            get('/api/drone/search/candidates/{id}/frame', self.candidate_frame),
            post('/api/drone/connect', self.connect),
            post('/api/drone/takeoff', self.takeoff),
            post('/api/drone/land', self.land),
            post('/api/drone/rtl', self.rtl),
            post('/api/drone/stop', self.stop),
            post('/api/drone/fly-to', self.fly_to),
            post('/api/drone/measure', self.measure),
            post('/api/drone/search', self.search),
            post('/api/drone/search/confirm', self.confirm),
            post('/api/drone/gimbal', self.gimbal),
            post('/api/drone/hover-over-car', self.hover_over_car),
            post('/api/drone/land-on-pad', self.land_on_pad),
            post('/api/vision/ask', self.ask),
            post('/api/video/offer', self.video_offer),
            post('/api/agent/mission', self.agent_mission),
            post('/api/agent/reply', self.agent_reply),
            get('/api/agent/missions/{id:int}/report', self.agent_report),
            get('/api/agent/photos/{name}', self.agent_photo),
            post('/api/ai/dispatch', self.dispatch),
            post('/api/drone/dispatch', self.dispatch),
            WebSocketRoute('/{path:path}', self.socket),
        ]


async def answer_refused(request, error):
    return JSONResponse({'error': str(error)}, status_code=error.status)


async def answer_failed(request, error):
    """A step that failed is an ordinary answer here; the dashboard shows its reason."""
    log.warning('%s %s: %s', request.method, request.url.path, error)
    return JSONResponse({'error': str(error) or type(error).__name__}, status_code=500)


def real_agent(**more):
    folder = Path(os.environ.get('MISSIONS_DIR') or Path(__file__).parents[3] / 'missions')
    return MissionManager(DroneClient(), LocalModel(), folder=folder, **more)


def create_app(drone, companion, agent=real_agent, service=None):
    """`agent(on_message, come_home, home)` makes the mission manager. `service`, the drone service, looks at a search's
    candidates again."""
    @asynccontextmanager
    async def lifespan(app):
        try:
            await drone.connect()
        except OSError as error:
            log.error('Could not open the PX4 link: %s', error)
        yield
        await gateway.agent.close()
        drone.close()
        await companion.close()

    gateway = Gateway(drone, companion, agent, service)
    return Starlette(
        routes=gateway.routes(), lifespan=lifespan,
        middleware=[Middleware(CORSMiddleware, allow_origins=['*'], allow_methods=['*'], allow_headers=['*'])],
        exception_handlers={
            Refused: answer_refused, RuntimeError: answer_failed, ValueError: answer_failed, OSError: answer_failed,
            KeyError: answer_failed, TypeError: answer_failed,
            Exception: answer_failed})  # this one also logs a traceback, for what nobody foresaw


def main():
    load_dotenv('.env')
    logging.basicConfig(level=logging.INFO, format='%(asctime)s [%(name)s] %(message)s')
    logging.getLogger('httpx').setLevel(logging.WARNING)  # one line for every poll of the VM
    app = create_app(DroneController(os.environ.get('MAVSDK_SYSTEM_ADDRESS') or 'udp://:14550'),
                     CompanionClient(os.environ.get('COMPANION_URL')), service=DroneClient())
    port = int(os.environ.get('PORT') or 4000)
    # An empty host listens on IPv4 and IPv6, so http://localhost works however it is looked up.
    uvicorn.run(app, host='', port=port, access_log=False, log_config=None, timeout_graceful_shutdown=1)


if __name__ == '__main__':
    main()
