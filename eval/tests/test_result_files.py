import json
import sys
import tempfile
import threading
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from result_files import write_new_json, write_result_keeping_existing  # noqa: E402


class WriteNewJsonTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def leftovers(self):
        return [p.name for p in self.dir.iterdir() if p.name.endswith(".tmp")]

    def test_writes_new_file(self):
        path = self.dir / "out.json"
        write_new_json(path, [{"a": "가"}])
        self.assertEqual(json.loads(path.read_text(encoding="utf-8")), [{"a": "가"}])
        self.assertEqual(self.leftovers(), [])

    def test_file_created_after_preflight_is_not_overwritten(self):
        # 시작할 때는 없던 파일을 다른 실행이 먼저 만든 경우
        path = self.dir / "out.json"
        path.write_text("다른 실행 결과", encoding="utf-8")
        with self.assertRaises(FileExistsError):
            write_new_json(path, [1])
        self.assertEqual(path.read_text(encoding="utf-8"), "다른 실행 결과")
        self.assertEqual(self.leftovers(), [])

    def test_keeping_existing_saves_under_new_name(self):
        path = self.dir / "out.json"
        path.write_text("다른 실행 결과", encoding="utf-8")
        written = write_result_keeping_existing(path, [2])
        self.assertNotEqual(written, path)
        self.assertEqual(path.read_text(encoding="utf-8"), "다른 실행 결과")
        self.assertEqual(json.loads(written.read_text(encoding="utf-8")), [2])

    def test_concurrent_runs_with_same_path_keep_both_results(self):
        path = self.dir / "out.json"
        barrier = threading.Barrier(2)
        written = []

        def run(value):
            barrier.wait()
            written.append((write_result_keeping_existing(path, [value]), value))

        threads = [threading.Thread(target=run, args=(v,)) for v in (1, 2)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertEqual(len({p for p, _ in written}), 2)
        for p, value in written:
            self.assertEqual(json.loads(p.read_text(encoding="utf-8")), [value])
        self.assertEqual(self.leftovers(), [])


if __name__ == "__main__":
    unittest.main()
