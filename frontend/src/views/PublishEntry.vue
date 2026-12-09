<script setup lang="ts">
import { onMounted } from 'vue'
// /publish 是 Vue 路由内的友好入口，直接跳到 public/publish 下的真实发布席页面
// （该页面使用原生 DOM + 共享策略核心，供真实浏览器 DOM 回归驱动）。
onMounted(() => window.location.replace('/publish/index.html'))
</script>

<template>
  <div style="padding: 48px; text-align: center">
    <p>正在进入模板发布席…</p>
    <p><a href="/publish/index.html">如未自动跳转，请点击打开模板发布席</a></p>
  </div>
</template>
