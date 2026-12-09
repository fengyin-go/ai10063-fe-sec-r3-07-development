<template>
  <div class="app-shell">
    <aside class="app-side">
      <h1 class="app-title">AI 智能合同审查台</h1>
      <nav class="nav-list">
        <a class="nav-item nav-item-external" href="/publish/index.html" data-testid="nav-publish-desk">📣 模板发布席（S11）</a>
        <RouterLink v-for="item in navItems" :key="item.path" :to="item.path" class="nav-item">
          {{ item.label }}
        </RouterLink>
      </nav>
    </aside>
    <main class="app-main">
      <header class="app-head">
        <span class="head-desc">AI 识别合同条款并标注风险点，支持人工复核与审查批次管理。</span>
      </header>
      <RouterView :key="$route.path" />
    </main>
  </div>
</template>

<script setup lang="ts">
const navItems = [{ label: "运营概览", path: "/" }, { label: "合同登记", path: "/contract" }, { label: "条款字典", path: "/clause_dict" }, { label: "风险标注", path: "/risk_label" }, { label: "审查记录", path: "/review_log" }, { label: "审查批次", path: "/review_batch" }, { label: "审查规则", path: "/rule_dict" }, { label: "比对报告", path: "/compare_report" }, { label: "签署人审核", path: "/signer_audit" }, { label: "法规库维护", path: "/law_library" }, { label: "合规检查", path: "/compliance" }, { label: "审查统计", path: "/review_stats" }, { label: "修订建议", path: "/revision" }, { label: "归档管理", path: "/archive" }, { label: "通知模板", path: "/notify_tmpl" }, { label: "访问控制", path: "/access_ctrl1" }, { label: "操作日志", path: "/audit_log" }, { label: "规则版本", path: "/rule_ver" }, { label: "版本发布", path: "/release_mgmt" }]
</script>
