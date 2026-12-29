"""把本次运行的暂停信号传给独立工作进程。"""
from pathlib import Path
from uuid import UUID, uuid4


class RequestPaused(Exception):
    """本次请求尚未计费。保留之前的调用和任务结果。"""


class PauseSignal:
    """运行期间保留一个空文件。暂停或结束时撤销该次运行的许可。"""

    def __init__(self, root, token=None):
        self.token = uuid4().hex if token is None else UUID(token).hex
        self.path = Path(root) / (".model-run-" + self.token)
        if token is None:
            self.path.touch(exist_ok=False)

    def set(self):
        self.path.unlink(missing_ok=True)

    def is_set(self):
        return not self.path.is_file()

    def check(self):
        if self.is_set():
            raise RequestPaused("已暂停。未发出下一次模型请求。")
