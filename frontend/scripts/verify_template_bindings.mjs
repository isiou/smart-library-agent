// 校验 SFC 模板绑定的标识符均在 setup 中定义

import { readdirSync, readFileSync, statSync } from 'node:fs'
import path from 'node:path'
import { compileScript, compileTemplate, parse } from '@vue/compiler-sfc'

/** walk信息 */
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
  // 校验模板引用的组件均已导入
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
