"""관리 기록·계획 테스트용 메모리 Firestore. 서비스가 쓰는 메서드만 있다.

트랜잭션은 전역 잠금으로 하나씩 실행하고, 쓰기는 커밋 때 한 번에 반영한다(실패하면 아무것도 안 바뀜).
ponytail: 실제 Firestore의 낙관적 재시도는 흉내 내지 않는다. 진짜 동시성은 에뮬레이터로 확인해야 한다.
"""
import threading
import uuid
from types import SimpleNamespace


class FakeStore:
    def __init__(self):
        self.docs: dict[str, dict] = {}
        self.lock = threading.Lock()
        self.writes = 0
        self.fail_reads = False

    def collection(self, name):
        return Collection(self, name)

    def transaction(self):
        return Transaction(self)

    def run(self, fn):
        with self.lock:
            tx = Transaction(self)
            result = fn(tx)
            for path, values in tx.pending:
                self.docs[path] = values
                self.writes += 1
            return result


class Document:
    def __init__(self, store, path):
        self.store, self.path = store, path
        self.id = path.rsplit("/", 1)[-1]

    def collection(self, name):
        return Collection(self.store, f"{self.path}/{name}")

    def get(self, transaction=None):
        if self.store.fail_reads:
            raise RuntimeError("unavailable")
        values = self.store.docs.get(self.path)
        return SimpleNamespace(id=self.id, exists=values is not None, to_dict=lambda: dict(values or {}))


class Collection:
    def __init__(self, store, path, filters=()):
        self.store, self.path, self.filters = store, path, filters

    def document(self, doc_id=None):
        return Document(self.store, f"{self.path}/{doc_id or uuid.uuid4().hex[:20]}")

    def where(self, field, op, value):
        return Collection(self.store, self.path, (*self.filters, (field, value)))

    def stream(self, transaction=None):
        if self.store.fail_reads:
            raise RuntimeError("unavailable")
        prefix = self.path + "/"
        for path, values in list(self.store.docs.items()):
            rest = path[len(prefix):]
            if path.startswith(prefix) and "/" not in rest and all(values.get(f) == v for f, v in self.filters):
                yield Document(self.store, path).get()


class Transaction:
    def __init__(self, store):
        self.store, self.pending = store, []

    def set(self, ref, values):
        self.pending.append((ref.path, dict(values)))

    create = set

    def update(self, ref, values):
        self.pending.append((ref.path, {**self.store.docs.get(ref.path, {}), **values}))
