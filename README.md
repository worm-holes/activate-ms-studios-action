# activate-ms-studios-action

一个 GitHub Action：激活 [ModelScope（魔搭）](https://modelscope.cn) 指定命名空间下所有**休眠/过期（Expired）**的创空间。

创空间长期不活跃会进入休眠状态，通过定时运行本 Action 即可自动将其唤醒，无需手动逐个激活。

## Inputs

| 输入      | 必填 | 默认值 | 说明                                                                   |
| --------- | ---- | ------ | ---------------------------------------------------------------------- |
| `token`   | 是   | -      | ModelScope SDK Token（魔搭个人中心 -> 访问令牌），建议存入仓库 Secrets |
| `targets` | 是   | -      | 要扫描的命名空间列表（用户名或组织名），用分号分隔，如 `userA;orgB`    |
| `delay`   | 否   | `0.5`  | 每次请求之间的间隔秒数                                                 |
| `hold`    | 否   | `5`    | 轮询创空间状态的间隔秒数                                               |
| `timeout` | 否   | `300`  | 等待单个创空间变为 Running 的最大秒数，超时视为激活失败                |

## 使用示例

在你的仓库中创建 `.github/workflows/activate-studios.yml`：

```yaml
name: Activate ModelScope Studios

on:
  schedule:
    # 每 6 小时运行一次
    - cron: '0 */6 * * *'
  workflow_dispatch:

jobs:
  activate:
    runs-on: ubuntu-latest
    steps:
      - name: Activate all expired studios
        uses: worm-holes/activate-ms-studios-action@main
        with:
          token: ${{ secrets.MODELSCOPE_TOKEN }}
          targets: 'your-username;your-org-name'
```

> 注意：GitHub 会因仓库长期不活跃而暂停 `schedule` 触发的任务，建议同时保留 `workflow_dispatch` 以支持手动触发。

## 获取 Token

1. 登录 [ModelScope](https://modelscope.cn)
2. 进入 个人中心 -> 访问令牌（SDK Token）
3. 复制 Token 并添加到仓库的 `Settings -> Secrets and variables -> Actions`，命名为 `MODELSCOPE_TOKEN`

## 工作原理

1. 使用 SDK Token 登录魔搭并获取会话 Cookie
2. 依次调用 `/api/v1/studios/{target}/list` 扫描每个目标命名空间下的创空间
3. 对状态为 `Expired` 的创空间调用 `/api/v1/studio/{repo}/start_expired` 接口激活
4. 轮询创空间状态直到变为 `Running` 或超时
5. 状态为 `Failed` 的创空间无法自动激活，仅输出警告；任一创空间激活失败时 Action 以非零状态退出

## 本地运行

```bash
pip install -r requirements.txt
export INPUT_TOKEN=your-sdk-token
export INPUT_TARGETS='userA;orgB'
python activate.py
```

## License

[Apache License 2.0](LICENSE)
