"""The folder each mission leaves behind (CONTRACT.md, "Mission folder")."""
import json
from pathlib import Path
import re

from contracts.agent import AgentMission, MissionReport

PHOTO = re.compile(r'(\d+)-(\w+)\.jpg')
LINK = '/api/agent/photos/'


class Records:

    def __init__(self, folder: Path):
        self.folder = Path(folder)

    def next_id(self) -> int:
        used = [int(p.name) for p in self.folder.glob('*') if p.name.isdigit()]
        return max(used, default=0) + 1

    def path(self, id: int, name: str) -> Path:
        path = self.folder / str(id) / name
        path.parent.mkdir(parents=True, exist_ok=True)
        return path

    def write(self, id: int, name: str, text: str):
        self.path(id, name).write_text(text.rstrip('\n') + '\n')

    def event(self, id: int, event):
        with self.path(id, 'events.jsonl').open('a') as log:
            log.write(event.model_dump_json() + '\n')

    def keep_photo(self, id: int, name: str, picture: bytes) -> str:
        """Gives the path the gateway shows it under."""
        self.path(id, f'photos/{name}.jpg').write_bytes(picture)
        return f'{LINK}{id}-{name}.jpg'

    def photo(self, name: str) -> bytes | None:
        found = PHOTO.fullmatch(name)
        path = found and self.folder / found[1] / 'photos' / f'{found[2]}.jpg'
        return path.read_bytes() if path and path.is_file() else None

    def end(self, mission: AgentMission):
        self.write(mission.id, 'report.md', mission.report or '')
        self.write(mission.id, 'mission.json', mission.model_dump_json(indent=1))

    def report(self, id: int) -> MissionReport | None:
        path = self.folder / str(id) / 'mission.json'
        if not path.is_file():
            return None
        mission = AgentMission.model_validate(json.loads(path.read_text()))
        answer, _, text = (mission.report or '').partition('\n')
        return MissionReport(id=id, request=mission.request, state=mission.state, answer=answer, text=text, pictures=mission.pictures)
