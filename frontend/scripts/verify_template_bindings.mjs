/**
 * 模板绑定检查（编译期）。
 *
 * Vue 的 `<script setup>` 模板引用不存在的绑定（例如 `SOURCE_LABEL` / `dayOf` / `fmt`）时，
 * `vite build` 仍然通过；只有运行时渲染到那一行才在控制台报
 * “Property ... was accessed during render but is not defined”。如果这个分支需要端点数据，
 * SSR 守卫也走不到 —— 回归绊线：活动中心的 `SOURCE_LABEL` / `dayOf` / `fmt` 三处漏改
 * 就是这么溜过去的。
 *
 * 这里用 `@vue/compiler-sfc`（由 `vue` 依赖提供，与 vue 同版本）把每个 SFC 的模板按
 * 真实 setup 绑定编译一遍：编译结果里剩下的 `_ctx.X` 就是“模板引用了 setup 里不存在
 * 的东西”。`$slots`、`$emit` 等 Vue 实例 API 以 `$` 开头，显式放行。
 */

import { readdirSync, readFileSync, statSync } from 'node:fs'
import path from 'node:path'
import { compileScript, compileTemplate, parse } from '@vue/compiler-sfc'

function walk(dir) {
  return readdirSync(dir).flatMap((name) => {
    const full = path.join(dir, name)
    return statSync(full).isDirectory() ? walk(full) : full.endsWith('.vue') ? [full] : []
  })
}

let failed = 0
let checked = 0
const files = walk(path.resolve('src')).sort()

for (const filename of files) {
  const relative = path.relative(process.cwd(), filename).replaceAll('\\', '/')
  const source = readFileSync(filename, 'utf8')
  const { descriptor } = parse(source, { filename })
  if (!descriptor.template || !descriptor.scriptSetup) continue

  let bindings = {}
  try {
    bindings = compileScript(descriptor, { id: relative }).bindings
  } catch (error) {
    failed += 1
    console.log(`  [XX] ${relative}: 编译 <script setup> 失败：${error.message}`)
    continue
  }

  const template = compileTemplate({
    source: descriptor.template.content,
    filename: relative,
    id: relative,
    compilerOptions: { bindingMetadata: bindings },
  })

  if (template.errors.length) {
    failed += 1
    console.log(`  [XX] ${relative}: 模板编译失败：${template.errors.map(String).join('; ')}`)
    continue
  }

  const refs = [...new Set(template.code.match(/_ctx\.[A-Za-z_$][\w$]*/g) || [])].filter(
    (ref) => !ref.startsWith('_ctx.$'),
  )
  // 模板里使用了未 import 的组件时，编译器生成 `_resolveComponent("X")`，
  // 而 `_ctx` 检查抓不到它 —— 构建与 SSR 都可能继续通过，运行时才白屏。
  const builtInComponents = new Set([
    'RouterLink',
    'RouterView',
    'router-link',
    'router-view',
    'transition',
    'transition-group',
    'keep-alive',
    'teleport',
    'suspense',
  ])
  const unresolvedComponents = [
    ...new Set(
      [...template.code.matchAll(/_resolveComponent\("([^"]+)"\)/g)]
        .map((match) => match[1])
        .filter((name) => !builtInComponents.has(name)),
    ),
  ]
  checked += 1
  if (refs.length || unresolvedComponents.length) {
    failed += 1
    const details = [
      refs.length ? `未解析的模板绑定 ${refs.join(', ')}` : '',
      unresolvedComponents.length ? `未 import 的组件 ${unresolvedComponents.join(', ')}` : '',
    ]
      .filter(Boolean)
      .join('；')
    console.log(`  [XX] ${relative}: ${details}`)
  }
}

if (failed) {
  console.log(`\n[XX] ${failed} 个 SFC 存在未解析的模板绑定；构建不会报错，运行时会白屏。`)
  process.exitCode = 1
} else {
  console.log(`[OK] ${checked} 个 SFC 的模板标识符都能解析到 setup 绑定。`)
}
