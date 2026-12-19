import os
import re
import json
import time
import smtplib
import requests
import schedule
import threading
import gradio as gr
from tqdm import tqdm
from datetime import datetime
from modelscope import HubApi
from packaging import version
from urllib.parse import unquote
from email.header import Header
from email.mime.text import MIMEText


class Monitor:
    def __init__(self):
        self.token = os.getenv("tokens").split(";")[0]
        if not self.token:
            raise EnvironmentError("请检查 token 环境变量!")

        self.email = os.getenv("email")
        if not self.email:
            raise EnvironmentError("请检查 email 环境变量!")

        self.smtp = os.getenv("smtp")
        if not self.smtp:
            raise EnvironmentError("请检查 smtp 环境变量!")

        self.hold = 5
        self.period = 1
        self.delay = 0.5
        self.reboot_period = 23
        self.endpoint = "https://www.modelscope.cn"
        self.ua = f"Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/150.0.0.0 Safari/537.36"
        try:
            self._parse_studio()
            self.cookie = self._parse_ck()
            self.header = {"User-Agent": self.ua, "Cookie": self.cookie}
            self.targets: list[str] = self._parse_tags()
            schedule.every(self.period).hours.do(self.activate)
            schedule.every(self.reboot_period).hours.do(self.self_restart)
            self.startime = datetime.now()
            threading.Thread(target=self._run_schedule, daemon=True).start()

        except Exception as e:
            self.send_email(f"监控器初始化出错: {e}")

    def _parse_studio(self):
        self.repo = os.getenv("STUDIO_NAME")
        self.me = os.getenv("STUDIO_PATH").split("studios/")[-1]
        self.this = f"{self.me}/{self.repo}"
        print(f"当前仓库名称: {self.this}")

    def _parse_ck(self):
        api = HubApi()
        api.login(self.token)
        ck_dict = api.session.cookies.get_dict()
        cookies = []
        for ck in ck_dict:
            cookies.append(f"{ck}={ck_dict[ck]}")

        return "; ".join(cookies)

    def _following(self, user: str):
        response = requests.get(
            f"{self.endpoint}/api/v1/profile/{user}",
            headers=self.header,
        )
        response.raise_for_status()
        return response.json()["Data"]["AlreadySubscribe"]

    def _list_members(self, org: str):
        members = []
        header = self.header
        header["x-csrf-token"] = unquote(
            self.cookie.split("csrf_token=")[-1].split(";")[0]
        )
        response = requests.put(
            f"{self.endpoint}/api/v1/organizations/{org}/members",
            headers=header,
            data=json.dumps({"PageNumber": 1, "PageSize": 1000}),
        )
        response.raise_for_status()
        member_lst = response.json()["Data"]["members"]
        for member in member_lst:
            username = member["Username"]
            role = member["RoleName"]
            if (self._following(username) and not role) or (role == "admin"):
                members.append(username)

        return members

    def _parse_tags(self):
        tags = os.getenv("targets").replace(" ", "").replace("\n", "")
        if tags and ";" in tags:
            return tags.split(";")

        return []

    def _smtp_api(
        self,
        content="SMTP 测试",
        subject="[ModelScope Tools 创空间] 提示邮件",
        title="[ModelScope Tools] 运行提示",
        smtp_server="smtp.qq.com",
        smtp_port=465,
    ):
        # 邮件内容
        body = f"""
        <html>
            <body>
                <h1>{title}</h1><br>
                {content}
            </body>
        </html>
        """
        # 构建邮件
        msg = MIMEText(body, "html", "utf-8")
        msg["Subject"] = Header(subject, "utf-8")
        msg["From"] = self.email
        msg["To"] = self.email
        log = None
        try:
            with smtplib.SMTP_SSL(smtp_server, smtp_port) as server:
                server.login(self.email, self.smtp)
                server.sendmail(self.email, [msg["To"]], msg.as_string())

            log = "邮件发送成功!"

        except smtplib.SMTPResponseException as e:
            if e.smtp_code == -1:
                log = "邮件发送成功!"
            else:
                raise Exception(f"邮件发送失败: {e}")

        return f"邮件内容: {body}<br><br>发送日志: {log}"

    def _run_schedule(self):
        self.activate()
        while True:
            schedule.run_pending()
            time.sleep(self.delay)

    def _list_studios(self, target: str):
        try:
            response = requests.put(
                f"{self.endpoint}/api/v1/studios/{target}/list",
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
            )
            response.raise_for_status()
            studios: list = response.json()["Data"]["Studios"]
            if studios:
                sleeps, fails = {}, []
                for studio in studios:
                    status = studio["Status"]
                    if status == "Expired":
                        sleeps[f"{target}/{studio['Name']}"] = studio["Visibility"] == 5
                    elif status == "Failed":
                        fails.append(
                            f"{self.endpoint}/studios/{target}/{studio['Name']}"
                        )

                return sleeps, fails

        except requests.exceptions.Timeout as e:
            print(f"超时: {e}, 重试中...")
            time.sleep(self.delay)
            return self._list_studios(target)

        except Exception as e:
            print(f"请求错误: {e}")

        return [], []

    def _activate_studio(self, repo: str, public: bool):
        repo_page = f"{self.endpoint}/studios/{repo}"
        status_api = f"{self.endpoint}/api/v1/studio/{repo}/status"
        start_expired_api = f"{self.endpoint}/api/v1/studio/{repo}/start_expired"
        try:
            header = {"User-Agent": self.ua} if public else self.header
            response = requests.put(start_expired_api, headers=header)
            response.raise_for_status()
            while (
                requests.get(status_api, headers=header).json()["Data"]["Status"]
                != "Running"
            ):
                requests.get(repo_page, headers=header)
                time.sleep(self.hold)

        except requests.exceptions.Timeout as e:
            print(f"激活 {repo} 失败: {e}, 重试中...")
            self._activate_studio(repo, public)

        except Exception as e:
            print(f"激活 {repo} 失败: {e}")

    def _restart_studio(self, repo: str):
        repo_page = f"{self.endpoint}/studios/{repo}"
        status_api = f"{self.endpoint}/api/v1/studio/{repo}/status"
        reboot_api = f"{self.endpoint}/api/v1/studio/{repo}/reset_restart"
        try:
            response = requests.put(reboot_api, headers=self.header)
            response.raise_for_status()
            time.sleep(self.hold)
            while (
                requests.get(status_api, headers=self.header).json()["Data"]["Status"]
                != "Running"
            ):
                requests.get(repo_page, headers=self.header)
                time.sleep(self.hold)

        except requests.exceptions.Timeout as e:
            print(f"激活创空间 {repo} 失败: {e}, 重试中...")
            self._restart_studio(repo)

        except Exception as e:
            print(f"激活创空间 {repo} 失败: {e}")

    def _time_diff(self, time1: datetime, time2: datetime):
        t_diff = time2 - time1
        days = t_diff.days
        hours = t_diff.seconds // 3600
        minutes = (t_diff.seconds % 3600) // 60
        seconds = t_diff.seconds % 60
        return f"{days} 天 {hours} 小时 {minutes} 分 {seconds} 秒"

    def _latest_gradio_ver(self):
        response = requests.get(f"{self.endpoint}/api/v1/studios/sdk-version/gradio")
        response.raise_for_status()
        return response.json()["Data"]["Versions"][0]["Version"]

    def _get_ver(self):
        response = requests.put(
            f"{self.endpoint}/api/v1/studios/{self.me}/list",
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
        )
        response.raise_for_status()
        studios = response.json()["Data"]["Studios"]
        for studio in studios:
            if studio["Name"] == self.repo:
                image_ver: str = studio["LastDeployConfig"]["ImageId"]
                return studio["SdkVersion"], image_ver.split("-")[-2]

        raise LookupError(f"获取创空间 {self.this} 信息失败!")

    def _latest_image_ver(self):
        response = requests.get(f"{self.endpoint}/api/v1/studios/images")
        response.raise_for_status()
        return re.search(
            r"-modelscope(\d+\.\d+\.\d+)",
            response.json()["Data"]["Versions"][0]["ImageName"],
        ).group(1)

    def check_ver(self):
        status = "Success"
        logs = None
        try:
            sdk_ver, img_ver = self._get_ver()
            late_ver = self._latest_gradio_ver()
            if version.parse(sdk_ver) < version.parse(late_ver):
                logs = f"当前 Gradio 版本 {sdk_ver}, 最新版本 {late_ver}, 需更新!<br>"
            else:
                logs = f"Gradio 已是 {sdk_ver} 最新版本, 无需更新!<br>"

            late_ver = self._latest_image_ver()
            if version.parse(img_ver) < version.parse(late_ver):
                logs += f"当前镜像版本 {img_ver}, 最新版本 {late_ver}, 需更新!"
            else:
                logs += f"镜像已是 {img_ver} 最新版本, 无需更新!"

        except Exception as e:
            status = f"检查版本出错: {e}"

        return status, logs

    def check_login(self):
        status = "Success"
        logs = ""
        try:
            response = requests.get(
                f"{self.endpoint}/api/v1/users/login/info",
                headers=self.header,
            )
            response.raise_for_status()
            logs += f"\n{response.json()}\n"

        except Exception as e:
            status = f"魔搭 cookie 失效，请重新获取: {e}"
            self.send_email(status)

        return status, logs

    def self_restart(self):
        status, logs = self.check_ver()
        if status != "Success":
            self.send_email(status)
        elif ", 需更新!" in logs:
            self.send_email(logs)

        status, _ = self.check_login()
        if status == "Success":
            threading.Thread(
                target=self._restart_studio,
                args=(self.this,),
                daemon=True,
            ).start()
        else:
            self.send_email(status)
            raise PermissionError(status)

    def activate(self):
        status = "Success"
        logs = ""
        try:
            status, _ = self.check_login()
            if status != "Success":
                raise PermissionError(status)

            sleeps = {}
            fails: list[str] = []
            for tag in tqdm(self.targets, desc="遍历创空间"):
                sleep, fail = self._list_studios(tag)
                sleeps.update(sleep)
                fails += fail
                time.sleep(self.delay)

            for sleep in tqdm(sleeps, desc="激活创空间"):
                threading.Thread(
                    target=self._activate_studio,
                    args=(
                        sleep,
                        sleeps[sleep],
                    ),
                    daemon=True,
                ).start()
                print(f"激活 {sleep}")
                logs += f"\n[{sleep}]({self.endpoint}/studios/{sleep})\n"
                time.sleep(self.delay)

            logs += f"\n[{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}] 激活完毕!\n"
            content = ""
            for fail in fails:
                errepo = fail.replace(self.endpoint, "")[1:]
                content += f"<a href='{fail}'>{errepo}</a><br>"

            if content:
                self.send_email(f"{content}创空间出错, 请尝试手动排查")

        except Exception as e:
            status = f"激活创空间出错: {e}"

        return status, logs

    def send_email(self, content="SMTP 测试"):
        status = "Success"
        logs = None
        try:
            logs = self._smtp_api(content)
        except Exception as e:
            status = f"邮件发送出错: {e}"
            print(status)

        return status, logs

    def tasklist(self):
        status = "Success"
        logs = None
        try:
            logs = f"\n已持续运行 {self._time_diff(self.startime, datetime.now())}\n"
            jobs = schedule.get_jobs()
            for job in jobs:
                prev_run = ""
                if job.last_run:
                    prev_run = (
                        f"上次运行: {job.last_run.strftime('%Y-%m-%d %H:%M:%S')}, "
                    )

                logs += f"\n每 {job.interval} 小时执行 {job.job_func.__name__} ({prev_run}下次运行: {job.next_run.strftime('%Y-%m-%d %H:%M:%S')})\n"

        except Exception as e:
            status = f"获取任务列表出错: {e}"

        return status, logs


def monitor():
    mon = Monitor()
    with gr.Row() as demo:
        with gr.Column():
            gradio_btn = gr.Button("检查环境版本更新")
            smtp_btn = gr.Button("SMTP 有效性测试")
            ck_btn = gr.Button("登录状态检查")
            task_btn = gr.Button("查看当前任务状态")
            activate_btn = gr.Button("目标创空间休眠激活")

        with gr.Column():
            status_bar = gr.Textbox(label="状态栏", buttons=["copy"])
            logs_bar = gr.Markdown(value="日志", container=True, buttons=["copy"])

        task_btn.click(fn=mon.tasklist, outputs=[status_bar, logs_bar])
        smtp_btn.click(fn=mon.send_email, outputs=[status_bar, logs_bar])
        ck_btn.click(fn=mon.check_login, outputs=[status_bar, logs_bar])
        activate_btn.click(fn=mon.activate, outputs=[status_bar, logs_bar])
        gradio_btn.click(fn=mon.check_ver, outputs=[status_bar, logs_bar])

    return demo
