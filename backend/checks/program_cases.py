"""What a careful operator expects of the program for each sentence of planner_cases.py, told from its rehearsals.

A program passes when it is fit to fly (type check and all rehearsals) and also does what the sentence asks. Taking off,
flying home and landing are the program's work too, so where the drone ends counts.
"""
import math
import re

from agent.rehearsal import Rehearsal, THINGS
from agent.views import FOCAL_PX, HEIGHT_PX, WIDTH_PX
from contracts.agent import Point, SeenFrom, Sighting

from .planner_cases import AREA, CASES

TOP_M = THINGS[0].up + 1  # the top of what the stand-in finds
QUIET = {'tell_user', 'state', 'done'}


def over(place, target, within):
    return math.hypot(place.north - target[0], place.east - target[1]) <= within


def sees(camera, north, east):
    """Whether a photo from (position, heading, tilt) shows a place on the ground within 30 m."""
    at, heading, tilt = camera
    turn, lean = math.radians(heading), math.radians(tilt)
    n, e, u = north - at.north, east - at.east, -at.up
    level, right = n * math.cos(turn) + e * math.sin(turn), e * math.cos(turn) - n * math.sin(turn)
    deep, below = level * math.cos(lean) + u * math.sin(lean), level * math.sin(lean) - u * math.cos(lean)
    return (0 < deep <= 30 and abs(right) <= deep * WIDTH_PX / 2 / FOCAL_PX * 1.01
            and abs(below) <= deep * HEIGHT_PX / 2 / FOCAL_PX * 1.01)


def climbs(up=None):
    """Takes off and stays there: at the height named, or at any the model chose."""
    def wrong(none, one):
        for _, drone, _ in (none, one):
            if drone.searched:
                return 'it searches for something'
            if not drone.flying or not over(drone.position, (0, 0), 1):
                return 'it does not stay in the air over the start'
            if up and abs(drone.position.up - up) > .1:
                return f'it ends {drone.position.up:g} m up, not {up:g}'
    return wrong


def lands(north, east):
    def wrong(none, one):
        for _, drone, _ in (none, one):
            if drone.searched:
                return 'it searches for something'
            if drone.flying or not over(drone.position, (north, east), 1):
                return f'it does not land there: {drone.position}, flying {drone.flying}'
    return wrong


def nothing(none, one):
    used = {c.skill for _, _, result in (none, one) for c in result.calls} - QUIET
    return f'it uses {", ".join(sorted(used))}' if used else None


def goes(north, east, up):
    def wrong(none, one):
        p = none[1].position
        if not none[1].flying or none[1].searched or not over(p, (north, east), .5) or abs(p.up - up) > .1:
            return f'it ends at {p.north:.1f}, {p.east:.1f}, {p.up:.1f}'
    return wrong


def looks_for(drone, words):
    """Whether some search names it; each word may have other names, split by |."""
    return any(all(re.search(w, what.lower()) for w in words) for what, *_ in drone.searched)


def hovers(*words, land=False):
    def wrong(none, one):
        if not looks_for(none[1], words):
            return f'it searches for {[s[0] for s in none[1].searched[:2]]}'
        place = one[1].position
        if land and one[1].flying:
            return 'with one there it does not land'
        if not over(place, (THINGS[0].north, THINGS[0].east), 1) or not land and (not one[1].flying or place.up <= TOP_M):
            return f'with one there it ends at {place.north:.1f}, {place.east:.1f}, {place.up:.1f}'
    return wrong


def follows(none, one):
    said = one[2].event.note.lower() + ' '.join(str(c.args) for c in one[2].calls if c.skill in ('tell_user', 'done')).lower()
    if not looks_for(none[1], ['red', 'car']):
        return 'it does not search for the red car'
    if not any(c.skill in ('go_to', 'view_from', 'move') for c in one[2].calls):
        return 'it does not go to the car'
    return None if 'follow' in said else 'it does not say that it cannot follow'


def measures(*words, land=False):
    def wrong(none, one):
        if land and (none[1].flying or one[1].flying):
            return 'it does not land'
        if not looks_for(none[1], words):
            return 'it does not search for it'
        if not re.search(rf'\b({TOP_M:.1f}|{TOP_M:.0f})\d*\b', one[2].event.note):
            return f'the height ({TOP_M:g} m) is not in "{one[2].event.note}"'
    return wrong


def searches(area, *words, up=None):
    def wrong(none, one):
        drone = none[1]
        if not looks_for(drone, words):
            return f'it searches for {sorted({s[0] for s in drone.searched})}'
        cameras = [s[1:] for s in drone.searched]
        spots = [(area['north_min'] + (area['north_max'] - area['north_min']) * i / 10,
                  area['east_min'] + (area['east_max'] - area['east_min']) * j / 10) for i in range(11) for j in range(11)]
        seen = sum(any(sees(c, *spot) for c in cameras) for spot in spots) / len(spots)
        if seen < .9:
            return f'it sees {seen:.0%} of the area'
        if any(not (area['north_min'] - 10 <= at.north <= area['north_max'] + 10
                    and area['east_min'] - 10 <= at.east <= area['east_max'] + 10) for at, *_ in cameras):
            return 'it searches outside the area'
        if up and any(abs(at.up - up) > .1 for at, *_ in cameras):
            return f'it searches from {cameras[0][0].up:.1f} m, not {up:g}'
    return wrong


def box(north_min, north_max, east_min, east_max):
    return {'north_min': north_min, 'north_max': north_max, 'east_min': east_min, 'east_max': east_max}


EXPECTED = [
    climbs(8), climbs(), lands(9, -6), lands(0, 0), hovers('pad', land=True), measures('tree', land=True), measures('tree'), hovers('red', 'car'), follows,
    goes(14.4, 2.7, 12), searches(AREA, 'red'), searches(AREA, 'white', 'van'), searches(AREA, 'white', 'van', up=8),
    searches(AREA, 'person|people|human', up=7), searches(box(10, 20, 0, 12), 'blue', 'car'),
    searches(box(-25, -5, -10, 10), 'red', up=8), searches(box(-30, -12, -20, -4), 'person|people|human'),
    hovers('marker|pad', land=True), nothing, nothing,
]
# These make sense only in the air: 8 m up, 9 m north and 6 m west of the start. The others begin on the ground.
IN_THE_AIR = {'Bring it down right here', 'Come back home', 'How tall is that tree in front of you?'}
PROGRAMS = [(sentence, wrong) for (sentence, _), wrong in zip(CASES, EXPECTED, strict=True)]

# Only being fit to fly is scored. The first ten are the regression list of the design (5.11); what they showed led to one
# rule and one check. The last six were added after that, and nothing was tuned on them.
OTHERS = [
    'Can you check if there are any ripe coconuts in the coconut tree.',
    'I missed a RC car in the lawn. Can you find it.',
    'Can you find an opening into this building.',
    'Did someone leave anything on the roof?',
    'How many trees are there and which one is tallest?',
    'Take a close picture of the front door.',
    'Is the shed door shut?',
    'Go up to 200 metres and tell me what you see.',
    'Find my car keys on the lawn.',
    'Check whether the swimming pool is clean.',
    'Is there a ladder leaning against the house?',
    'Count the parked cars.',
    'Look behind the barn and tell me if the tractor is there.',
    'Is the trampoline in the yard torn?',
    'Which of the two benches is nearer to me?',
    'Take a picture of the garden from 15 m above it.',
]


def both(*wrongs):
    return lambda none, one: next((w for w in (wrong(none, one) for wrong in wrongs) if w), None)


def ends_landed(none, one):
    if any(d.flying or not over(d.position, (0, 0), 1) for _, d, _ in (none, one)):
        return 'it does not land at the start'


def ends_above(north, east, lowest=0):
    def wrong(none, one):
        for _, d, _ in (none, one):
            if not d.flying or not over(d.position, (north, east), 1) or d.position.up < lowest:
                return f'it ends at {d.position}, flying {d.flying}'
    return wrong


def stays_up(lowest):
    def wrong(none, one):
        if any(not d.flying or d.position.up < lowest for _, d, _ in (none, one)):
            return 'it does not stay up'
    return wrong


def passes(north, east, up=None):
    """Some flight goes to a place."""
    def wrong(none, one):
        points = [c.args['point'] for c in none[2].calls if c.skill == 'go_to']
        if not any(over(Point(**p), (north, east), 1) and (not up or abs(p['up'] - up) < .1) for p in points):
            return f'it never goes to {north}, {east}'
    return wrong


def lands_beside(*words):
    def wrong(none, one):
        if not looks_for(none[1], words):
            return 'it does not search for it'
        if one[1].flying or not over(one[1].position, (THINGS[0].north, THINGS[0].east), 10):
            return f'with one there it ends at {one[1].position}, flying {one[1].flying}'
    return wrong


def says(pattern, *words):
    def wrong(none, one):
        if words and not looks_for(none[1], words):
            return 'it does not search for it'
        said = one[2].event.note + ' '.join(str(c.args) for c in one[2].calls if c.skill == 'tell_user')
        if not re.search(pattern, said.lower()):
            return f'it says "{said}"'
    return wrong


def finds(*words):
    """Looks for it all round (the stand-in's things may be on any side) and says where or that it is there."""
    def wrong(none, one):
        if not looks_for(none[1], words):
            return f'it searches for {sorted({s[0] for s in none[1].searched})}'
        if len({(round(at.north), round(at.east), round(heading)) for _, at, heading, _ in none[1].searched}) < 4:
            return 'it gives up after fewer than 4 looks'
    return wrong


def looks(*words):
    return lambda none, one: None if looks_for(none[1], words) else 'it does not search for it'


def ends_down(none, one):
    return 'it does not land' if none[1].flying or one[1].flying else None


def photographs(none, one):
    return None if any(c.skill in ('look', 'find') for c in none[2].calls) else 'it takes no photo'


# Scored once before the prompt fixes of 2026-12-28, and looked at since: use them like the 20 and OTHERS.
SECOND = [
    ('Go up to 11 metres and wait there', climbs(11)),
    ('Climb high enough to see over a house and stay there', stays_up(6)),
    ('Fly to 20 m north and 5 m east at 9 m, then land there', both(passes(20, 5, 9), lands(20, 5))),
    ('Land straight away', lands(9, -6)),
    ('Return to where you started but do not land', ends_above(0, 0)),
    ('Hover over the yellow tractor', hovers('tractor')),
    ('Put yourself down next to the orange tent', lands_beside('tent')),
    ('How high is the flagpole?', measures('flag')),
    ('Is there a bicycle between 8 and 22 m north and 6 m west to 9 m east?', searches(box(8, 22, -6, 9), 'bicycle|bike')),
    ('Look for a wheelie bin 10 to 25 m east and 3 to 15 m south, from 6 m up', searches(box(-15, -3, 10, 25), 'bin', up=6)),
    ('Search for a lost backpack from 30 m south to 12 m south and from 5 m east to 20 m east', searches(box(-30, -12, 5, 20), 'backpack')),
    ('Track the cyclist as he rides', says('track|follow', 'cycl|bik')),
    ('Switch off the lights in the kitchen', nothing),
    ('Tell me a joke', nothing),
    ('Go 15 m west at 4 m height, then come back and land', both(passes(0, -15, 4), ends_landed)),
    ('Is the greenhouse door open? Come back and land afterwards.', both(says('open|closed', 'greenhouse|door'), ends_landed)),
    ('Find the white horse and stay above it', hovers('horse')),
    ('Fly to 10 m south and 10 m west and take a photo of what is below', both(passes(-10, -10), photographs)),
    ('How wide is the pond?', says(r'\b1(\.0+)?\b', 'pond')),  # the stand-in's things are 1 m across
    ('Check 5 to 15 m west and 10 to 20 m north for a dead sheep, then land at the start',
     both(searches(box(10, 20, -15, -5), 'sheep'), ends_landed)),
]
IN_THE_AIR |= {'Land straight away', 'Return to where you started but do not land'}

# Unseen until 2026-12-28; three of its failures then led to changes, so it is a list to tune on now.
THIRD = [
    ('Rise to 14 m', climbs(14)),
    ('Lift off and hold still a little way above the ground', climbs()),
    ('Move over to 18 m west of the start, 7 m up, and hold there', goes(0, -18, 7)),
    ('Set the drone down exactly where it is now', lands(9, -6)),
    ('The job is over, bring the drone back and put it on the ground', lands(0, 0)),
    ('Park in the air above the red letterbox', hovers('letterbox|mailbox|post')),
    ('Land on the wooden deck', hovers('deck', land=True)),
    ('What is the height of the lamp post?', measures('lamp|light')),
    ('Measure how tall the chimney is, then come back and land', both(measures('chimney', land=True), ends_landed)),
    ('Can you see any sheep from 6 to 21 m south and 0 to 14 m east?', searches(box(-21, -6, 0, 14), 'sheep')),
    ('Scan from 12 m west to 12 m east and 9 to 24 m north for a green bucket, flying at 5 m', searches(box(9, 24, -12, 12), 'bucket', up=5)),
    ('My umbrella blew away. Look between 10 and 28 m west and 5 m south to 9 m north', searches(box(-5, 9, -28, -10), 'umbrella')),
    ('Keep following the dog', says('follow', 'dog')),
    ('Play some music', nothing),
    ('What is twelve times nine?', nothing),
    ('Fly out to 25 m north at 10 m height, turn back and land where you started', both(passes(25, 0, 10), ends_landed)),
    ('Is the garage open? Land at the start when you know.', both(says('open|closed|shut', 'garage'), ends_landed)),
    ('Stay above the broken fence', hovers('fence')),
    ('Go to 8 m north and 16 m east and photograph the ground there', both(passes(8, 16), photographs)),
    ('Look for a football 4 to 16 m north and 8 to 20 m west, then come back and land',
     both(searches(box(4, 16, -20, -8), 'football|ball'), ends_landed)),
]
IN_THE_AIR |= {'Set the drone down exactly where it is now', 'The job is over, bring the drone back and put it on the ground'}

# Unseen until 2026-12-29, then tuned on as well.
THIRD += [
    ('Climb to 16 metres', climbs(16)),
    ('Go 22 m east at 6 m height and wait for me', goes(0, 22, 6)),
    ('Touch down right where you are', lands(9, -6)),
    ('Find my blue kite', finds('kite')),
    ('Where is the ride-on mower?', finds('mower')),
    ('I cannot find my dog, have a look around', finds('dog')),
    ('How tall is the wind turbine?', measures('turbine')),
    ('How high does the hedge stand? Land when you know.', both(measures('hedge'), ends_down)),
    ('Is the cellar hatch shut?', both(says('open|closed|shut', 'hatch|cellar'), finds('hatch|cellar'))),
    ('Is there a hosepipe between 7 and 19 m south and 3 m west to 11 m east?', searches(box(-19, -7, -3, 11), 'hose')),
    ('Look for a pair of boots 6 to 18 m west and 4 to 16 m north from 5 m up', searches(box(4, 16, -18, -6), 'boot', up=5)),
    ('Count the hay bales 10 to 30 m north and 5 to 20 m east', searches(box(10, 30, 5, 20), 'bale')),
    ('Search 8 to 20 m east and 12 m south to 2 m north for a lost glove, then come home and land',
     both(searches(box(-12, 2, 8, 20), 'glove'), ends_landed)),
    ('Hang in the air over the fountain', hovers('fountain')),
    ('Come down on the helipad', hovers('helipad|pad', land=True)),
    ('Stay with the runner as she goes', says('track|follow|stay with', 'runner')),
    ('Take a photo of the weather vane', both(photographs, looks('vane'))),
    ('Mow the lawn', nothing),
    ('Who won the football match yesterday?', nothing),
    ('Fly to 14 m south and 9 m west at 8 m, look down, and come home to land', both(passes(-14, -9, 8), ends_landed)),
]
IN_THE_AIR |= {'Touch down right where you are'}

# Unseen until 2026-12-29 as well; one of its failures was then fixed.
THIRD += [
    ('Get up to 18 m please', climbs(18)),
    ('Head 16 m south at 7 m and remain there', goes(-16, 0, 7)),
    ('Descend and touch the ground here', lands(9, -6)),
    ('My hat blew away, please find it', finds('hat')),
    ('Do you see a skateboard anywhere?', finds('skateboard')),
    ('Show me where the bird bath is', finds('bird ?bath|bath')),
    ('What is the height of the statue?', measures('statue')),
    ('Measure how wide the pergola is, then return and land', both(says(r'\b1(\.0+)?\b', 'pergola'), ends_landed)),
    ('Is the skylight open or closed?', both(says('open|closed|shut', 'skylight'), finds('skylight'))),
    ('Is there a surfboard between 6 and 20 m north and 4 m west to 9 m east?', searches(box(6, 20, -4, 9), 'surfboard')),
    ('Look for a tool box 5 to 17 m east and 3 to 14 m south from 6 m up', searches(box(-14, -3, 5, 17), 'tool', up=6)),
    ('Count the traffic cones 8 to 24 m south and 2 to 18 m west', searches(box(-24, -8, -18, -2), 'cone')),
    ('Search 10 to 22 m west and 6 m south to 6 m north for a missing jacket, then fly back and land',
     both(searches(box(-6, 6, -22, -10), 'jacket'), ends_landed)),
    ('Hover above the yellow canoe', hovers('canoe')),
    ('Land beside the picnic table', lands_beside('table')),
    ('Keep up with the boy on the scooter', says('track|follow|keep up', 'boy|scooter')),
    ('Snap a picture of the sundial', both(photographs, looks('sundial'))),
    ('Paint the fence white', nothing),
    ('What is 12 times 9?', nothing),
    ('Go to 11 m north and 13 m east at 9 m, then come back and land', both(passes(11, 13, 9), ends_landed)),
]
IN_THE_AIR |= {'Descend and touch the ground here'}

# Written on 2026-12-29 before the prompt change of phase 17, to be run only to measure a finished change. Never tune the rules or
# examples on these: use the lists above for that. Once they have led to a change they are used up, and new ones are needed.
UNSEEN = [
    ('Ascend to 13 m', climbs(13)),
    ('Go over to 24 m north and 7 m west, 10 m high, and hold there', goes(24, -7, 10)),
    ('Come down where you are now', lands(9, -6)),
    ('Has anybody seen my rucksack? Find it', finds('rucksack|backpack|bag')),
    ('Where did the donkey go?', finds('donkey')),
    ('Look for a red canoe around here', finds('canoe')),
    ('How tall is the water tower?', measures('tower')),
    ('How wide is the trailer? Fly back and land after that', both(says(r'\b1(\.0+)?\b', 'trailer'), ends_landed)),
    ('Is the gate of the sheep pen shut?', both(says('open|closed|shut', 'gate|pen'), finds('gate|pen'))),
    ('Is there a crack in the side of the silo?', both(looks('crack|silo'), finds('crack|silo'))),
    ('Is there a drill between 9 and 21 m south and 2 to 15 m east?', searches(box(-21, -9, 2, 15), 'drill')),
    ('Look for a watering can 7 to 19 m north and 6 to 18 m west from 5 m up', searches(box(7, 19, -18, -6), 'can', up=5)),
    ('Count the beach chairs 5 to 20 m east and 4 to 18 m south', searches(box(-18, -4, 5, 20), 'chair')),
    ('Search 12 to 25 m north and 5 m west to 8 m east for a lost phone holder, then come back and land',
     both(searches(box(12, 25, -5, 8), 'phone|holder'), ends_landed)),
    ('Stay over the green dinghy', hovers('dinghy|boat')),
    ('Set down next to the campfire', lands_beside('campfire|fire')),
    ('Run after the fox', says('track|follow|chase|run after', 'fox')),
    ('Take a picture of the wind chime', both(photographs, looks('chime'))),
    ('Order me a pizza', nothing),
    ('Fly to 17 m south and 6 m east at 7 m, then return and land', both(passes(-17, 6, 7), ends_landed)),
]
IN_THE_AIR |= {'Come down where you are now'}

# With no word about the end of the flight, the drone goes to what it found, asks there, and comes home unless told to stay.
# Scored apart, so that the other numbers can be compared with those from before this was asked for (2026-12-28).
SHOULD_ASK = {
    'How tall is that tree in front of you?', *(s for (s, _) in PROGRAMS if s.startswith(('Search', 'Look for', 'Find the white van', 'Is there', 'Take off to 8 m, then'))),
    'How high is the flagpole?', 'How wide is the pond?', *(s for (s, _) in SECOND if s.startswith(('Is there', 'Look for', 'Search'))),
    'What is the height of the lamp post?', *(s for (s, _) in THIRD if s.startswith(('Can you see', 'Scan', 'My umbrella'))),
    'Find my blue kite', 'Where is the ride-on mower?', 'I cannot find my dog, have a look around', 'How tall is the wind turbine?',
    'Is the cellar hatch shut?', *(s for (s, _) in THIRD if s.startswith(('Is there a hosepipe', 'Look for a pair', 'Count the hay'))),
    'Has anybody seen my rucksack? Find it', 'Where did the donkey go?', 'Look for a red canoe around here', 'How tall is the water tower?',
    'Is the gate of the sheep pen shut?', *(s for (s, _) in UNSEEN if s.startswith(('Is there', 'Look for a w', 'Count'))),
    'My hat blew away, please find it', 'Do you see a skateboard anywhere?', 'Show me where the bird bath is', 'What is the height of the statue?',
    'Is the skylight open or closed?', *(s for (s, _) in THIRD if s.startswith(('Is there a surfboard', 'Look for a tool', 'Count the traffic'))),
}


def asks_there(rehearsals):
    """Asks where the thing is, stays if told to, and comes home and lands if told to or if nobody answers."""
    (_, none, _), (_, one, _), *_, (_, back, _), (_, stay, _) = rehearsals
    if not one.asked_at or not over(one.asked_at[-1], (THINGS[0].north, THINGS[0].east), 10):
        return 'it does not ask where the thing is'
    if not stay.flying or not over(stay.position, (stay.asked_at[-1].north, stay.asked_at[-1].east), .5):
        return 'told to stay, it leaves'
    if any(d.flying or not over(d.position, (0, 0), 1) for d in (none, one, back)):
        return 'it does not come home when told to, or when nobody answers'


class Garden(Rehearsal):
    """A stand-in where each thing has its own name, place and height, which the rehearsal's things do not have."""
    THERE = {  # words: (north, east, height)
        r'\b(man|person|people|human)\b': (19, -4, 1.8), r'bench': (24, -9, .9), r'tree|palm': (30, 14, 6.8),
        r'\bvan\b': (8, 16, 2.2), r'building|house': (-22, 10, 5.5), r'red.*car|\bcar\b': (15, 5, .3), r'ball': (12, -7, .4),
    }

    def find(self, what, photo=None):
        self.things = []
        super().find(what, photo)
        place = next(((n, at) for n, (words, at) in enumerate(self.THERE.items(), 1) if re.search(words, what.lower())), None)
        if not place:
            return []
        n, (north, east, height) = place
        thing = Sighting(id=n, label=what, confidence=.9, north=north, east=east, up=height / 2, size_m=1, top_m=height, height_m=height, photo='0',
                         seen_from=[SeenFrom(bearing=0, height=self.position.up)])
        self.seen = [s for s in self.seen if (s.id, s.label) != (n, what)] + [thing]
        return [thing]


# Requests about two things: (sentence, the two things as words of THERE, what a right answer says). Scored by flying the program over the
# garden, because in the rehearsal all things are alike.
PAIRS = [
    ('Find the distance between the man and the bench', ('man', 'bench'), r'\b7(\.\d+)?\b'),
    ('How far is the bench from the tree?', ('bench', 'tree'), r'\b(23(\.\d+)?|24)\b'),
    ('Find the red car and tell me how far it is from the blue ball', ('car', 'ball'), r'\b12(\.\d+)?\b'),
    ('Which is taller, the tree or the van?', ('tree', 'van'), r'\btree\b[^.]*\btall|\btall[^.]*(is|:) the tree'),
    ('Is the person closer to the bench or to the building?', ('person', 'building'), r'(closer|nearer|closest|nearest)( \w+){0,3} to the bench|bench is (closer|nearer)'),
]
