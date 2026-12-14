from fastapi import HTTPException
from .. import store as db


def require(table, ident):
    # table is only supplied by application code, never by requests.
    r = db.one(f"SELECT * FROM {table} WHERE id=?", (ident,))
    if not r:
        raise HTTPException(404, "记录不存在")
    return r
