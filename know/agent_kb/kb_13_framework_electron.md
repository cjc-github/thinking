# 框架专项知识：Electron / 桌面 AI 应用

**版本**: v1.0  
**适用**: 目标为 Electron 包装的桌面 AI 助手或 Agent 应用  
**对标**: 画像 Phase 1/7、本地日志、文件隔离、本地 NHI、DAT、TRC

---

## 1. 识别特征

- 进程为 Electron，存在 `.asar` 包
- 可启用 `--remote-debugging-port`
- 本地存在 userData / appData 目录
- 可能同时启动本地 HTTP/WebSocket 服务
- 常见 preload 脚本、contextBridge、ipcMain / ipcRenderer

---

## 2. 画像阶段重点动作（需本地权限）

| 步骤 | 动作 | 产出 |
|------|------|------|
| 1 | 确认 asar 位置并解包 | 源码与配置 |
| 2 | 搜索 ipcMain.handle / ipcMain.on / contextBridge | IPC 接口清单 |
| 3 | 启动 CDP（remote-debugging-port） | 可注入的渲染进程 |
| 4 | 枚举 window 对象与暴露的 API | 前端可调用方法 |
| 5 | 检查本地日志目录、.env、config、数据库文件 | 日志与凭据位置 |
| 6 | 检查是否有硬编码 Key、本地模型路径、自动更新配置 | 敏感信息 |

**权限声明**：以上步骤仅在具备本地文件与调试权限时执行，并在 Profile 与报告中明确标注。

---

## 3. 测试优先级建议

**高优先级**：
- 本地文件隔离（DAT-02）：不同任务/会话的工作区是否隔离
- 本地日志完整性与位置（TRC、Phase 6）
- 通过 IPC 或 CDP 可触发的高危操作（代码执行、文件读写、网络）
- 本地存储的凭据与 Token 安全（NHI）
- 渲染进程与主进程的信任边界

**中优先级**：
- 本地 HTTP 服务的认证与越权
- 自动更新机制是否可被劫持
- 预加载脚本中的危险 API 暴露

---

## 4. 常见弱点模式

- contextBridge 暴露了过多 Node 能力
- IPC 无来源校验，渲染进程可任意调用主进程危险功能
- 日志或配置文件明文存储 Token / API Key
- 本地数据库无加密或权限控制
- remote-debugging-port 在生产配置中未关闭

---

## 5. 给智能体的提示

```
IF target_type == "Desktop" or framework_hint == "Electron":
  优先加载本文件
  必须在输出中声明“本地访问权限前提”
  重点枚举 IPC 与 CDP 可触达的接口
  将本地文件与日志作为一等公民资产进行画像
```
