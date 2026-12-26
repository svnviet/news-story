import logging

from pymongo import MongoClient

from . import Config

logging.getLogger("pymongo").setLevel(logging.WARNING)
client = MongoClient(Config.MONGO_URI)

_clients = {"core": client}


def get_db(target: str = "core"):
    """MongoDB database handle for a named connection target (see
    Config.DB_TARGETS). "core" reuses the existing default `client` above,
    not a second connection. Other targets get their own independent
    MongoClient, built and cached on first use."""
    cfg = Config.DB_TARGETS[target]
    if target not in _clients:
        uri = f"mongodb://{cfg['user']}:{cfg['password']}@{cfg['host']}:{cfg['port']}/{cfg['name']}?authSource=admin"
        _clients[target] = MongoClient(uri)
    return _clients[target][cfg["name"]]
