from taut.ir.dsl import BYTES, INT, STR, F, List, Msg, Ref, schema

SCHEMA = schema(
    Entry=Msg(key=F(1, STR), codec=F(2, STR), payload=F(3, BYTES), next_id=4),
    Snapshot=Msg(version=F(1, INT), entries=F(2, List(Ref.Entry)), next_id=3),
)
