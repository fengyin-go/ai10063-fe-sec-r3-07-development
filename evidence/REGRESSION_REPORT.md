# S11 模板发布席 · 真实浏览器 DOM 策略回归报告

- 生成时间：2026-12-09T01:00:07.849Z
- 浏览器：Playwright + 真实 Chromium 131.0.6778.33
- 前端：http://127.0.0.1:5173/publish/index.html　后端：http://127.0.0.1:8000
- 断言：**42/42 通过**，全部通过

## 证据包

- `01-initial-preview.json` — 初次预览的允许元素、文字、属性与请求证据（真实 DOM + 后端交叉比对）
- `02-save-reopen.json` — 保存→整页重开→重新打开：标记以原文显示、导出字节一致
- `03-rule-degradation.json` — 规则降级（base_only）：未知标记被真实 DOM 策略拦截
- `conflict-flow.json` — 撤销旧审核人、部分批准、冻结、继任重发、批准发布、旧成功版可用
- `samples-reusable.json` — 仍可复用的真实样本及其当前许可可用性
- `screenshots/` — 各阶段与冲突关键步骤截图；`downloads/` — 导出字节样本

## 断言明细

- ✅ 01 真实 Chromium 可运行并解析发布席
- ✅ 01 浏览器 DOM 策略结论=pass
- ✅ 01 浏览器与后端策略结论一致
- ✅ 01 允许元素含 em/p/x-harmless-note
- ✅ 01 未知标记节点决策 allowed 且带 data-kind/title
- ✅ 01 允许属性证据含 x-harmless-note@data-kind/title
- ✅ 01 预览 live DOM 真的包含未知标记元素
- ✅ 01 空段在真实 DOM 中存在且为空
- ✅ 01 DOM 解码文字包含实体真值 A&B/©/引号
- ✅ 01 留存回放请求证据(POST check 200)
- ✅ 02 保存请求 200 且请求体携带完整原文
- ✅ 02 重开后 textarea 原文逐字一致
- ✅ 02 原文视图文本逐字一致
- ✅ 02 所有标记以原文显示（pre 内无标记子元素）
- ✅ 02 原文视图包含四类标记字面量
- ✅ 02 重开请求 200
- ✅ 02 导出文件字节与模板原文完全相同
- ✅ 02 导出保留实体写法
- ✅ 03 规则降级后浏览器 DOM 策略=blocked
- ✅ 03 降级后生效凭据为空（例外停用）
- ✅ 03 降级拦截 x-harmless-note 且原因 tag_not_allowed
- ✅ 03 降级允许元素仅剩基础标签 em/p
- ✅ 03 降级 live 预览 DOM 不含未知标记元素
- ✅ 03 降级 live 预览仍保留强调元素
- ✅ 03 留存降级回放请求证据
- ✅ CF1 旧审核人权限已撤销
- ✅ CF1 旧例外凭据连带 suspended
- ✅ CF2 撤销后候选回放 blocked
- ✅ CF2 页面策略面板显示 blocked
- ✅ CF3 生成 exception_independent 部分发布
- ✅ CF3 剩余记录归属新审核人林澈且 open
- ✅ CF3 可复用基础样本三个
- ✅ CF4 候选冻结且快照锁定（此前 partial_approved）
- ✅ CF5 新审核人重发的凭据 active 且覆盖未知标记
- ✅ CF6 解除冻结回到 partial_approved
- ✅ CF7 全量批准（当前许可覆盖全部元素）
- ✅ CF8 候选 published 并生成新 release
- ✅ CF8 剩余记录全部闭合
- ✅ CF8 旧成功版 rel-old-success 仍 available
- ✅ CF9 旧成功版导出字节等于固定语料（旧成功版继续可用）
- ✅ CF9 旧版本回滚生成新候选且旧版本仍 available
- ✅ CF10 浏览器页面无未捕获 pageerror

## 复现

```bash
bash /workspace/regression/run_all_checks.sh   # 起服务 + API 56 项 + 本浏览器回归
# 或单独运行：
node /workspace/regression/run-browser-regression.mjs
```
