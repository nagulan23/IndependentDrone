"""The drone service on the VM, over HTTP (CONTRACT.md, "Drone service")."""
import asyncio
from contextlib import asynccontextmanager
import os

from contracts.agent import AimAt, Blocked, Fly, LimitReached, Look, Lost, Move, Scan, ServiceError, State, TakeOff
import httpx

ERRORS = {'Blocked': Blocked, 'LimitReached': LimitReached, 'Lost': Lost}
SIGN_OF_LIFE_S = 0.5  # the drone hovers after 1.5 s without a request


class DroneClient:
    """Raises Blocked, LimitReached or Lost, as contracts.agent.DroneService says."""

    def __init__(self, url=None):
        self.http = httpx.AsyncClient(base_url=url or os.environ.get('DRONE_SERVICE_URL') or 'http://192.168.64.3:8100',
                                      timeout=httpx.Timeout(100, connect=5), trust_env=False)

    async def _ask(self, method, path, body=None):
        try:
            answer = await self.http.request(method, path, json=body)
        except httpx.HTTPError as error:
            raise Lost(f'the drone service does not answer ({type(error).__name__})') from None
        if answer.status_code == 409:
            problem = ServiceError.model_validate(answer.json())
            raise ERRORS[problem.error](problem.reason)
        if answer.is_error:
            raise ValueError(answer.json().get('error', answer.reason_phrase))
        return answer

    @asynccontextmanager
    async def in_touch(self):
        """The drone waits and flies on only while it hears from us: after 5 s of silence it goes home. So a mission runs
        inside this, or the drone leaves while the model is thinking."""
        async def keep_talking():
            while True:
                await asyncio.sleep(SIGN_OF_LIFE_S)
                try:
                    await self._ask('GET', '/state')
                except (Lost, ValueError):
                    pass  # the next command will say so
        talking = asyncio.create_task(keep_talking())
        try:
            yield self
        finally:
            talking.cancel()

    async def _command(self, path, message):
        async with self.in_touch():
            return await self._ask('POST', path, message.model_dump() if message else {})

    async def take_off(self, command: TakeOff) -> None:
        await self._command('/take_off', command)

    async def land(self) -> None:
        await self._command('/land', None)

    async def fly(self, command: Fly) -> None:
        await self._command('/fly', command)

    async def move(self, command: Move) -> None:
        await self._command('/move', command)

    async def aim(self, command: AimAt) -> None:
        await self._command('/aim', command)

    async def look(self) -> Look:
        return Look.model_validate((await self._command('/look', None)).json())

    async def photo(self, photo_id: str) -> bytes:
        return (await self._ask('GET', f'/photos/{photo_id}.jpg')).content

    async def depth(self, photo_id: str) -> bytes:
        return (await self._ask('GET', f'/photos/{photo_id}/depth.png')).content

    async def scan(self) -> Scan:
        return Scan.model_validate((await self._ask('GET', '/scan')).json())

    async def state(self) -> State:
        return State.model_validate((await self._ask('GET', '/state')).json())
