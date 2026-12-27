"""The JSON schemas of every message, for whoever cannot import the types.

`python -m contracts.schema` prints them; contracts/schemas.json holds the result, and a test
fails when the two differ.
"""
import json

from pydantic import BaseModel
from pydantic.json_schema import models_json_schema

from . import agent, companion, gateway


def models():
    found = {}
    for module in (gateway, companion, agent):
        for name, item in vars(module).items():
            if (isinstance(item, type) and issubclass(item, BaseModel) and item.__module__ == module.__name__
                    and not name.startswith('_') and name != 'Message'):
                found[f'{module.__name__}.{name}'] = item
    return found


def schemas():
    _, schema = models_json_schema([(m, 'validation') for m in models().values()], title='Drone contracts')
    return json.dumps(schema, indent=1, sort_keys=True) + '\n'


if __name__ == '__main__':
    print(schemas(), end='')
