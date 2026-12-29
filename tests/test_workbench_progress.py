"""工作台只展示当前规划尝试的进度。"""
import tempfile
import unittest
from pathlib import Path

from mod_factory import project
from mod_factory.runner import read_json, write_json
from mod_factory.workbench import Workbench


class PlanningProgressTests(unittest.TestCase):
    def setUp(self):
        base = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.app = Workbench(base / "projects", base / "unused")
        self.root = self.app.projects / "demo"
        project.create_project(self.root, "测试规划进度", "Demo.Progress", 2, [])
        self.app.active[self.root] = "正在规划"
        self.progress = self.root / "attempts/planner/2/progress.json"
        self.progress.parent.mkdir(parents=True)
        self.state = read_json(self.root / "project.json")
        self.state["status"] = "planning"
        self.state["planner"].update(status="running", attempts=[
            {"directory": "attempts/planner/1", "requests": [
                {"stage": "project-task", "started": 1, "status": "validation_failed", "task_id": "fish"}
            ]},
            {"directory": "attempts/planner/2"}
        ])
        write_json(self.root / "project.json", self.state)

    def activity(self, **progress):
        write_json(self.progress, progress)
        return self.app.detail(self.root)["activity"]

    def test_stages_and_task_diagnostics(self):
        self.assertIn("分配角色和物品", self.activity(stage="project-outline", attempt=1))
        task = dict(task="willy_stock", index=2, total=3)
        self.assertEqual(self.activity(stage="project-task", attempt=1, **task),
                         "正在规划任务 2/3 · willy_stock")
        self.assertEqual(self.activity(stage="project-repair", attempt=2, **task),
                         "正在局部修复方案 2/3 · willy_stock · 第 1 次修正")
        event, = self.app.detail(self.root)["diagnostics"]
        self.assertEqual((event["task_id"], event["status"]), ("fish", "validation_failed"))
        self.assertEqual(self.activity(stage="project-plan", attempt=3), "正在安排制作任务 · 第 2 次修正")

    def test_ignore_invalid_or_stale_progress(self):
        self.assertEqual(self.app.detail(self.root)["activity"], "正在规划")
        for index, total in [(True, 3), (1, "3"), (0, 3), (4, 3), (1, 101)]:
            with self.subTest(index=index, total=total):
                self.assertEqual(self.activity(stage="project-task", attempt=1, index=index, total=total,
                                               task="<span>bad</span>"), "正在规划任务")
        self.assertEqual(self.activity(stage="project-task", attempt=False), "正在规划")
        self.assertEqual(self.activity(stage="unknown", attempt=1), "正在规划")
        self.state["status"] = "running"
        write_json(self.root / "project.json", self.state)
        self.assertEqual(self.activity(stage="project-outline", attempt=1), "正在规划")
