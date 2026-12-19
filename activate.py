import os
import sys
import time
import json
import requests
from datetime import datetime
from modelscope import HubApi

ENDPOINT = "https://www.modelscope.cn"
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/150.0.0.0 Safari/537.36"
REQUEST_TIMEOUT = 60


class StudioActivator:
    def __init__(
        self, token: str, targets: list[str], delay: float, hold: float, timeout: float
    ):
        self.delay = delay
        self.hold = hold
        self.timeout = timeout
        self.targets = targets
        self.header = {"User-Agent": UA, "Cookie": self._login_cookie(token)}

    def _login_cookie(self, token: str) -> str:
        api = HubApi()
        api.login(token)
        cookies = api.session.cookies.get_dict()
        return "; ".join(f"{name}={value}" for name, value in cookies.items())

    def _list_studios(self, target: str):
        """扫描 target 命名空间，返回休眠创空间 {repo: 是否公开} 与异常创空间链接。"""
        response = requests.put(
            f"{ENDPOINT}/api/v1/studios/{target}/list",
            data=json.dumps(
                {
                    "PageNumber": 1,
                    "PageSize": 1000,
                    "Name": "",
                    "SortBy": "gmt_modified",
                    "Order": "desc",
                }
            ),
            headers=self.header,
            timeout=REQUEST_TIMEOUT,
        )
        response.raise_for_status()
        studios: list = response.json()["Data"]["Studios"]
        sleeps, fails = {}, []
        for studio in studios:
            status = studio["Status"]
            if status == "Expired":
                sleeps[f"{target}/{studio['Name']}"] = studio["Visibility"] == 5
            elif status == "Failed":
                fails.append(f"{ENDPOINT}/studios/{target}/{studio['Name']}")

        return sleeps, fails

    def _activate_studio(self, repo: str, public: bool):
        repo_page = f"{ENDPOINT}/studios/{repo}"
        status_api = f"{ENDPOINT}/api/v1/studio/{repo}/status"
        start_expired_api = f"{ENDPOINT}/api/v1/studio/{repo}/start_expired"
        header = {"User-Agent": UA} if public else self.header
        response = requests.put(
            start_expired_api, headers=header, timeout=REQUEST_TIMEOUT
        )
        response.raise_for_status()
        deadline = time.monotonic() + self.timeout
        while True:
            response = requests.get(status_api, headers=header, timeout=REQUEST_TIMEOUT)
            response.raise_for_status()
            if response.json()["Data"]["Status"] == "Running":
                return

            if time.monotonic() > deadline:
                raise TimeoutError(f"等待创空间 {repo} 启动超时")

            requests.get(repo_page, headers=header, timeout=REQUEST_TIMEOUT)
            time.sleep(self.hold)

    def run(self) -> int:
        print(
            f"[{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}] 开始扫描目标命名空间: {', '.join(self.targets)}"
        )
        sleeps, fails = {}, []
        for target in self.targets:
            print(f"扫描 {target} 的创空间...")
            sleep, fail = self._list_studios(target)
            sleeps.update(sleep)
            fails += fail
            time.sleep(self.delay)

        if not sleeps:
            print("没有需要激活的创空间")

        errors = []
        for sleep in sleeps:
            print(f"激活 {sleep}")
            try:
                self._activate_studio(sleep, sleeps[sleep])
            except Exception as e:
                errors.append(f"{sleep}: {e}")
            time.sleep(self.delay)

        for fail in fails:
            print(f"警告: 创空间 {fail} 状态为 Failed, 无法自动激活, 请手动排查")

        if errors:
            print("以下创空间激活失败:")
            for error in errors:
                print(f"  - {error}")
            return 1

        print(f"[{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}] 激活完毕!")
        return 0


def main():
    token = os.getenv("INPUT_TOKEN")
    if not token:
        print("错误: 缺少必需输入 token", file=sys.stderr)
        sys.exit(1)

    targets = [
        item.strip()
        for item in os.getenv("INPUT_TARGETS", "").replace("\n", "").split(";")
        if item.strip()
    ]
    if not targets:
        print("错误: 缺少必需输入 targets", file=sys.stderr)
        sys.exit(1)

    try:
        activator = StudioActivator(
            token,
            targets,
            delay=float(os.getenv("INPUT_DELAY", "0.5")),
            hold=float(os.getenv("INPUT_HOLD", "5")),
            timeout=float(os.getenv("INPUT_TIMEOUT", "300")),
        )
    except Exception as e:
        print(f"登录魔搭失败: {e}", file=sys.stderr)
        sys.exit(1)

    sys.exit(activator.run())


if __name__ == "__main__":
    main()
