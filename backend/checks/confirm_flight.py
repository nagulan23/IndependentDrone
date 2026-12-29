"""What was found is looked at again from three sides before a program gets it: a blue toy car, wrongly taken for a red one, is
dropped and a red one stays. Real drone and model, no gateway; one flight of about 5 minutes over the phase 4 and 14 scenes.

`python -m checks.confirm_flight`. Needs the camera simulation with `phase4_car.sh` (red car, blue decoy) and `phase14_objects.sh place`
(the red toy car 15 m north, 5 m east), linked to PX4, and Ollama with the model. The blue one is found as "blue toy car" and then
called red, which is what the model did on its own in a real flight (missions/4, photo 3).
"""
import asyncio
import math

from agent.drone import DroneClient
from agent.model import LocalModel
from agent.runtime import Runtime
from contracts.agent import Point

TOY, BLUE = (15.0, 5.0), (-7.0, 8.0)  # north, east of the two things, from the scene scripts


async def fly():
    told = []
    runtime = Runtime(DroneClient(), LocalModel(), tell=told.append)
    try:
        async with runtime.drone.in_touch():
            await runtime.take_off(6)
            await runtime.go_to(Point(north=7, east=5, up=5), Point(north=TOY[0], east=TOY[1], up=.2))
            red = await runtime.find('red toy car')
            await runtime.go_to(Point(north=0, east=8, up=5), Point(north=BLUE[0], east=BLUE[1], up=.5))
            blue = await runtime.find('blue toy car')
            print(f'    found: {[(s.label, round(s.north), round(s.east)) for s in [*red, *blue]]}')
            assert red and blue, 'the sweep part did not find both the red and the blue car'
            for s in blue:  # the model's own mistake: a blue car boxed as a red toy car
                runtime.sightings.things[s.id] = s.model_copy(update={'label': 'red toy car'})
            kept = await runtime.known('red toy car')
            print(f'    kept: {[(round(s.north), round(s.east), round(s.size_m, 2)) for s in kept]}')
            for text in told:
                print(f'    told: {text}')
            assert any(math.dist((s.north, s.east), TOY) < 1.2 for s in kept), 'the red toy car was dropped'
            assert not any(math.dist((s.north, s.east), BLUE) < 2 for s in kept), 'the blue car was kept'
            assert told, 'the user was not told'
    finally:
        await runtime.go_to(Point(north=0, east=0, up=5))
        await runtime.land()


if __name__ == '__main__':
    asyncio.run(asyncio.wait_for(fly(), 600))
    print('[confirm_flight] PASS')
