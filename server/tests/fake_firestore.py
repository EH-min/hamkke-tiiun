"""관리 기록·계획 테스트용 메모리 Firestore. 서비스가 쓰는 메서드만 있다.

트랜잭션은 전역 잠금으로 하나씩 실행하고, 쓰기는 커밋 때 한 번에 반영한다(실패하면 아무것도 안 바뀜).
replay=True면 Firestore가 경합 때 하듯 함수를 한 번 버리고 다시 실행한다(재시도에 부작용이 새는지 확인용).
읽기는 깊은 복사를 돌려줘 커밋 전 수정이 저장소에 새지 않는다.
ponytail: 경합 자체(다른 트랜잭션과 겹침)는 흉내 내지 않는다. 진짜 동시성은 에뮬레이터로 확인해야 한다.
"""
import copy
import threading
import uuid
from types import SimpleNamespace


class FakeStore:
    def __init__(self):
        self.docs: dict[str, dict] = {}
        self.lock = threading.Lock()
        self.writes = 0
        self.fail_reads = False
        self.replay = False

    def collection(self, name):
        return Collection(self, name)

    def transaction(self):
        return Transaction(self)

    def run(self, fn):
        with self.lock:
            if self.replay:
                fn(Transaction(self))  # 첫 시도는 커밋하지 않고 버린다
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
        return SimpleNamespace(id=self.id, exists=values is not None, to_dict=lambda: copy.deepcopy(values or {}))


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
