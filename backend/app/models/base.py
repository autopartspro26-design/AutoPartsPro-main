from datetime import datetime, timezone

from sqlalchemy.dialects import mysql
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.sql.expression import ClauseElement

from app.extensions import db

BigIntID = db.BigInteger().with_variant(db.Integer(), "sqlite")
BigIntUnsigned = mysql.BIGINT(unsigned=True).with_variant(db.Integer(), "sqlite")
IntUnsigned = mysql.INTEGER(unsigned=True).with_variant(db.Integer(), "sqlite")
DateTimeMs = mysql.DATETIME(fsp=3).with_variant(db.DateTime(), "sqlite")
MoneyType = db.Numeric(12, 2)

MYSQL_TABLE_ARGS = {
    "mysql_engine": "InnoDB",
    "mysql_charset": "utf8mb4",
    "mysql_collate": "utf8mb4_unicode_ci",
}


class ServerNow(ClauseElement):
    """Dialect-aware CURRENT_TIMESTAMP(3) default expression."""


@compiles(ServerNow, "mysql")
def _compile_server_now_mysql(_element, _compiler, **_kw):
    return "CURRENT_TIMESTAMP(3)"


@compiles(ServerNow, "sqlite")
def _compile_server_now_sqlite(_element, _compiler, **_kw):
    return "CURRENT_TIMESTAMP"


class ServerNowOnUpdate(ClauseElement):
    """Dialect-aware CURRENT_TIMESTAMP(3) ON UPDATE CURRENT_TIMESTAMP(3) expression."""


@compiles(ServerNowOnUpdate, "mysql")
def _compile_server_now_on_update_mysql(_element, _compiler, **_kw):
    return "CURRENT_TIMESTAMP(3) ON UPDATE CURRENT_TIMESTAMP(3)"


@compiles(ServerNowOnUpdate, "sqlite")
def _compile_server_now_on_update_sqlite(_element, _compiler, **_kw):
    return "CURRENT_TIMESTAMP"


def utc_now() -> datetime:
    """Return naive UTC timestamp for DATETIME(3) columns."""
    return datetime.now(timezone.utc).replace(tzinfo=None)
