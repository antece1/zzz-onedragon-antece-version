from __future__ import annotations

from concurrent.futures import CancelledError, Future, ThreadPoolExecutor, TimeoutError
from threading import Lock

from one_dragon.base.conditional_operation.atomic_op import AtomicOp
from one_dragon.utils import thread_utils
from one_dragon.utils.log_utils import log

# 当前执行1个 新的打断1个 即理论最多2个同时运行
_od_op_task_executor = ThreadPoolExecutor(thread_name_prefix='_od_op_task_executor', max_workers=4)


class OperationExecutor:

    def __init__(
        self,
        op_list: list[AtomicOp],
        trigger_time: float,
    ):
        """
        指令执行器 用于管理如何执行/终止一串指令
        """
        self.op_list: list[AtomicOp] = op_list
        self.trigger_time: float = trigger_time  # 触发时间

        self.running: bool = False
        self._current_op: AtomicOp | None = None  # 当前执行的指令
        self._current_future: Future | None = None  # 当前指令提交到线程池的任务 停止时取消还没开始执行的
        self._async_ops: list[AtomicOp] = []  # 执行过异步操作
        self._op_lock: Lock = Lock()  # 操作锁 用于保证stop里的一定是最后执行的op

    def run_async(self) -> Future:
        """
        异步执行
        :return:
        """
        self.running = True
        future: Future = _od_op_task_executor.submit(self._run)
        future.add_done_callback(thread_utils.handle_future_result)
        return future

    def _run(self) -> bool:
        """
        执行
        :return: 是否完成所有指令了
        """
        for idx in range(len(self.op_list)):
            with self._op_lock:
                if not self.running:
                    # 被stop中断了 不继续后续的操作
                    break
                self._current_op = self.op_list[idx]
                if self._current_op.async_op:
                    self._async_ops.append(self._current_op)
                future: Future = _od_op_task_executor.submit(self._current_op.execute)
                future.add_done_callback(thread_utils.handle_future_result)
                self._current_future = future

            # 使用短超时循环等待，以便能响应 stop()
            while not future.done():
                if not self.running:
                    break
                try:
                    future.result(timeout=0.05)
                except TimeoutError:
                    continue
                except CancelledError:
                    # 被 stop() 取消 线程池里还没开始执行
                    break
                except Exception:
                    log.error('指令执行出错', exc_info=True)
                    break

            with self._op_lock:
                if not self.running:
                    # 被stop中断了 那么应该认为这个op没有执行完 不进行后续判断
                    break
                self._current_op = None
                self._current_future = None
                if self.running and idx == len(self.op_list) - 1:
                    self.running = False
                    return True

        return False

    def stop(self) -> bool:
        """
        停止运行
        :return: 停止前是否已经完成所有指令了
        """
        with self._op_lock:
            if not self.running:
                # _run里面已经把op执行完了 就不需要额外的停止操作了
                self._current_op = None
                self._current_future = None
                self._async_ops.clear()
                return True

            self.running = False
            # 线程池忙时 当前指令可能还在排队；不取消的话 它会在下面的松开之后才按下（例如普攻按住鼠标左键），
            # 按键就再也没人松开。已经开始执行的取消不了，按下会先记进按键账本，停止时的松开能看到它。
            # 松开类指令不取消：它可能在松开上一串指令按住、留给这一串松开的键，取消了就没人松开；
            # 晚一点执行最多多发一次松开，无害（线程池按顺序执行，也会在下一串指令开始前执行）
            if self._current_future is not None:
                if not self._is_release_op(self._current_op):
                    self._current_future.cancel()
                self._current_future = None
            if self._current_op is not None:
                self._current_op.stop()
                self._current_op = None
            for op in self._async_ops:
                op.stop()
            self._async_ops.clear()
            return False

    @staticmethod
    def _is_release_op(op: AtomicOp | None) -> bool:
        """
        是否只做松开的指令（自动战斗的「按键-xxx-松开」）
        按键指令用 release 标记松开（btn_dodge、btn_normal_attack 等），通用按键指令用 is_release
        """
        return op is not None and (getattr(op, 'release', False) is True or getattr(op, 'is_release', False) is True)

    @staticmethod
    def after_app_shutdown() -> None:
        """
        整个脚本运行结束后的清理
        """
        _od_op_task_executor.shutdown(wait=False, cancel_futures=True)
