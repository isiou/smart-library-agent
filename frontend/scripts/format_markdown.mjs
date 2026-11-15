#!/usr/bin/env node
/**
 * 格式化仓库内所有第一方 Markdown。
 *
 * Prettier CLI 的 glob 从 frontend/ 出发会扫到 ../backend/.venv 与 node_modules，
 * 这里改用显式目录遍历，跳过依赖、运行期数据与工具缓存。
 */
import { readdir, readFile, writeFile } from 'node:fs/promises'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import prettier from 'prettier'

const here = path.dirname(fileURLToPath(import.meta.url))
const root = path.resolve(here, '../..')
const config = JSON.parse(await readFile(path.resolve(here, '../.prettierrc'), 'utf8'))

const SKIP_DIRS = new Set([
  '.git',
  '.venv',
  '.workbuddy',
  '.pytest_cache',
  '.ruff_cache',
  '__pycache__',
  'data',
  'dist',
  'lib-data',
  'node_modules',
])

// pytest 的 basetemp 目录（.gitignore 的 pytest-of-*）只放测试产物，不参与格式检查。
const isIgnoredDir = (name) => SKIP_DIRS.has(name) || name.startsWith('pytest-of-')

async function collect(dir, files) {
  for (const entry of await readdir(dir, { withFileTypes: true })) {
    if (entry.name.startsWith('.')) continue
    const full = path.join(dir, entry.name)
    if (entry.isDirectory()) {
      if (!isIgnoredDir(entry.name)) await collect(full, files)
    } else if (entry.name.endsWith('.md')) {
      files.push(full)
    }
  }
}

const mode = process.argv.includes('--write') ? 'write' : 'check'
const files = []
await collect(root, files)
files.sort()

const changed = []
for (const file of files) {
  const source = await readFile(file, 'utf8')
  const options = { ...config, filepath: file }
  if (mode === 'write') {
    const formatted = await prettier.format(source, options)
    if (formatted !== source) {
      await writeFile(file, formatted)
      changed.push(file)
    }
  } else if (!(await prettier.check(source, options))) {
    changed.push(file)
  }
}

const rel = (file) => path.relative(root, file).split(path.sep).join('/')
if (mode === 'write') {
  for (const file of changed) console.log(`[OK] ${rel(file)}`)
  console.log(`[OK] ${files.length} 个 Markdown 文件，重排 ${changed.length} 个`)
} else if (changed.length) {
  for (const file of changed) console.log(`[!!] ${rel(file)}`)
  console.log(`[!!] ${changed.length}/${files.length} 个 Markdown 文件不符合 Prettier`)
  process.exitCode = 1
} else {
  console.log(`[OK] ${files.length} 个 Markdown 文件格式一致`)
}
