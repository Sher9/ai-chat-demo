// 零依赖 Markdown -> HTML 渲染器，作用于已转义文本。
// 与 web 端 markdown.js 保持一致的解析规则（代码块、行内代码、加粗、斜体、链接、列表、标题、引用、水平线）。
export function escapeHtml(text) {
  return text
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
}

function renderInline(text) {
  return text
    .replace(/`([^`]+)`/g, (_, c) => `<code>${c}</code>`)
    .replace(/\*\*([^*]+)\*\*/g, (_, c) => `<strong>${c}</strong>`)
    .replace(/\*([^*]+)\*/g, (_, c) => `<em>${c}</em>`)
    .replace(/\[([^\]]+)\]\(([^)]+)\)/g, (_, t, u) => `<a href="${u}" target="_blank" rel="noopener">${t}</a>`)
}

export function renderMarkdown(md) {
  if (!md) return ''
  const lines = md.split('\n')
  let html = ''
  let inCode = false
  let code = ''
  let listType = null

  function closeList() {
    if (listType) {
      html += `</${listType}>`
      listType = null
    }
  }

  for (let raw of lines) {
    const line = raw.replace(/\t/g, '  ')
    if (line.startsWith('```')) {
      if (!inCode) {
        closeList()
        inCode = true
        code = ''
      } else {
        html += `<pre><code>${escapeHtml(code)}</code></pre>`
        inCode = false
      }
      continue
    }
    if (inCode) {
      code += (code ? '\n' : '') + line
      continue
    }

    if (line.trim() === '') {
      closeList()
      continue
    }
    if (/^### /.test(line)) {
      closeList()
      html += `<h3>${renderInline(escapeHtml(line.slice(4)))}</h3>`
    } else if (/^## /.test(line)) {
      closeList()
      html += `<h2>${renderInline(escapeHtml(line.slice(3)))}</h2>`
    } else if (/^# /.test(line)) {
      closeList()
      html += `<h1>${renderInline(escapeHtml(line.slice(2)))}</h1>`
    } else if (/^> /.test(line)) {
      closeList()
      html += `<blockquote>${renderInline(escapeHtml(line.slice(2)))}</blockquote>`
    } else if (/^---+$/.test(line.trim())) {
      closeList()
      html += '<hr/>'
    } else if (/^\s*[-*] /.test(line)) {
      if (listType !== 'ul') {
        closeList()
        html += '<ul>'
        listType = 'ul'
      }
      html += `<li>${renderInline(escapeHtml(line.replace(/^\s*[-*] /, '')))}</li>`
    } else if (/^\s*\d+\. /.test(line)) {
      if (listType !== 'ol') {
        closeList()
        html += '<ol>'
        listType = 'ol'
      }
      html += `<li>${renderInline(escapeHtml(line.replace(/^\s*\d+\. /, '')))}</li>`
    } else {
      closeList()
      html += `<p>${renderInline(escapeHtml(line))}</p>`
    }
  }
  if (inCode) html += `<pre><code>${escapeHtml(code)}</code></pre>`
  closeList()
  return html
}
