from concurrent.futures import Future

from one_dragon.utils.log_utils import log


def handle_future_result(future: Future):
    if future.cancelled():
        # 主动取消的任务（例如停止自动战斗时取消排队中的按键）不算失败
        return
    try:
        future.result()
    except Exception:
        log.error('异步执行失败', exc_info=True)
