"""An invented pets service for the api adapter's tests."""
import json
import sys

PETS = [{"name": "Rex"}]


def list_pets():
    return 200, json.dumps(PETS)


if __name__ == "__main__":
    print("ok" if "--health" in sys.argv else list_pets()[1])
