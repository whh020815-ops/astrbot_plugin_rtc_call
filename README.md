# astrbot_plugin_rtc_call

给 [AstrBot](https://github.com/AstrBotDevs/AstrBot) 用的 QQ 群语音通话指令插件（Windows + KoishiRTC 通话桥）。

管理员在**白名单群**里 @机器人 说一句话，就能让机器人发起或结束 QQ 群语音通话。

## 指令

| 指令 | 说明 |
| --- | --- |
| `@机器人 发起通话` | 在群里发起 QQ 群语音通话，并邀请发指令的管理员（手机 QQ 接听即可进入） |
| `@机器人 结束通话` | 挂断并退出当前通话；同时暂停「自动加入」10 分钟，避免马上又加回去 |

只有 **管理员**（AstrBot `admins_id`）且 **白名单群**（`platform_settings.id_whitelist`）里的指令才会生效。

## 依赖

- AstrBot 4.x（在 4.30.3 上测试）
- [KoishiRTC](https://github.com/Touch-Night/KoishiRTC) 的 QQ 控制桥（Windows 版，默认监听 `http://127.0.0.1:6110`）
- 控制桥 token 文件：`<RTCQQ>/runtime/control.token`
- 机器人的 QQ 已登录、且在目标群里

> 本插件只调用控制桥的 HTTP 接口，不包含任何第三方代码。群语音底层（NapCat / AVSDK Host / KoishiRTC）需要单独部署。

## 安装

1. 把本目录放进 AstrBot 的插件目录：
   `AstrBot/instances/<你的实例>/core/data/plugins/astrbot_plugin_rtc_call/`
2. 按你的实际路径修改 `main.py` 顶部的两个常量：

```python
CONTROL_URL = 'http://127.0.0.1:6110'          # KoishiRTC 控制桥地址
TOKEN_FILE = r'D:\DFY\rtc\RTCQQ\runtime\control.token'   # 控制桥 token 文件
```

3. 重启 AstrBot（或在 WebUI 插件页重载插件）。

## 工作原理

- `发起通话`：`POST /v1/groups/start`，参数 `{requestId, groupId, inviteeIds:[管理员QQ]}`；若检测到上次通话残留（`call is already active`），会先尝试退出残留通话再重试一次。
- `结束通话`：`POST /v1/groups/leave`（群通话）或 `POST /v1/calls/hangup`（私聊通话），并写 `no_autojoin.json` 让语音助手暂停自动加入。
- 自动清理和重试逻辑都在插件内，失败时会直接把控制桥返回的原因回复到群里。

## 已知限制

- 目前只实现了群语音的「发起 / 结束」；接听、私聊通话等接口控制桥也支持，但本插件未封装。
- QQ 原生通话状态偶尔出现「清理未确认」残留，插件会自动尝试清理一次；仍失败时需要重启通话组件。
- Windows 端通话链路依赖 KoishiRTC，其上游对 Windows 的实际通话验证仍在进行中。

## License

MIT
