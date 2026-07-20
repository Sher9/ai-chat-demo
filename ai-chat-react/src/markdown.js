// 轻量 Markdown -> HTML（零依赖，兼容 Node 12 / Vite 2）。
// 支持：标题/加粗/斜体/删除线/行内代码/代码块/引用/列表/分隔线/链接/表格。
// 文本先转义，链接仅放行 http(s)/mailto/相对路径，防 XSS。
function esc(s){return s.replace(/&/g,"&amp;").replace(/</g,"&lt;").replace(/>/g,"&gt;");}
function escAttr(s){return s.replace(/"/g,"&quot;").replace(/'/g,"&#39;");}

function parseInline(text){
  const codes=[];
  let t=text.replace(/`([^`]+)`/g,function(_,c){codes.push(c);return " C"+(codes.length-1)+" ";});
  t=t.replace(/\[([^\]]+)\]\(([^)\s]+)\)/g,function(_,label,url){
    const safe=/^(https?:|mailto:|\/|#)/i.test(url)?url:"#";
    return '<a href="'+escAttr(safe)+'" target="_blank" rel="noopener noreferrer">'+label+"</a>";
  });
  t=t.replace(/\*\*([^*]+)\*\*/g,"<strong>$1</strong>");
  t=t.replace(/__([^_]+)__/g,"<strong>$1</strong>");
  t=t.replace(/(^|[^*])\*([^*\n]+)\*/g,"$1<em>$2</em>");
  t=t.replace(/~~([^~]+)~~/g,"<del>$1</del>");
  t=t.replace(/ C(\d+) /g,function(_,i){return "<code>"+esc(codes[+i])+"</code>";});
  return t;
}

function alignOf(a){
  if(/^:.*:$/.test(a||""))return "center";
  if(/:$/.test(a||""))return "right";
  if(/^:/.test(a||""))return "left";
  return "left";
}

function splitRow(r){
  return r.split("|").map(function(c){return c.trim();}).filter(function(c,idx,arr){return !(idx===0&&c==="")&&!(idx===arr.length-1&&c==="");});
}

function parseMarkdown(src){
  const lines=(src||"").split(/\n/);
  const out=[];
  let i=0,listType=null;
  const closeList=function(){if(listType){out.push("</"+listType+">");listType=null;}};
  while(i<lines.length){
    const line=lines[i];
    const fence=line.match(/^```(\w*)\s*$/);
    if(fence){
      closeList();
      const buf=[];i++;
      while(i<lines.length&&!/^```\s*$/.test(lines[i])){buf.push(lines[i]);i++;}
      i++;
      out.push("<pre><code>"+esc(buf.join("\n"))+"</code></pre>");
      continue;
    }
    if(/^(\s*[-*_]){3,}\s*$/.test(line)){closeList();out.push("<hr/>");i++;continue;}
    const h=line.match(/^(#{1,6})\s+(.*)$/);
    if(h){closeList();const l=h[1].length;out.push("<h"+l+">"+parseInline(esc(h[2]))+"</h"+l+">");i++;continue;}
    if(/^>\s?/.test(line)){
      closeList();
      const buf=[];
      while(i<lines.length&&/^>\s?/.test(lines[i])){buf.push(lines[i].replace(/^>\s?/,""));i++;}
      out.push("<blockquote>"+parseInline(esc(buf.join(" ")))+"</blockquote>");
      continue;
    }
    if(/^\s*\|.*\|\s*$/.test(line)&&i+1<lines.length&&/^\s*\|?[\s:|-]+\|?\s*$/.test(lines[i+1])&&/-/.test(lines[i+1])){
      closeList();
      const headers=splitRow(line);
      const aligns=splitRow(lines[i+1]);
      i+=2;
      const rows=[];
      while(i<lines.length&&/^\s*\|.*\|\s*$/.test(lines[i])){rows.push(splitRow(lines[i]));i++;}
      let html="<table><thead><tr>";
      headers.forEach(function(hh,k){html+="<th style=\"text-align:"+alignOf(aligns[k])+"\">"+parseInline(esc(hh))+"</th>";});
      html+="</tr></thead><tbody>";
      rows.forEach(function(r){html+="<tr>";r.forEach(function(c,k){html+="<td style=\"text-align:"+alignOf(aligns[k])+"\">"+parseInline(esc(c))+"</td>";});html+="</tr>";});
      html+="</tbody></table>";
      out.push(html);
      continue;
    }
    const ul=line.match(/^\s*[-*+]\s+(.*)$/);
    if(ul){if(listType!=="ul"){closeList();out.push("<ul>");listType="ul";}out.push("<li>"+parseInline(esc(ul[1]))+"</li>");i++;continue;}
    const ol=line.match(/^\s*\d+\.\s+(.*)$/);
    if(ol){if(listType!=="ol"){closeList();out.push("<ol>");listType="ol";}out.push("<li>"+parseInline(esc(ol[1]))+"</li>");i++;continue;}
    if(/^\s*$/.test(line)){closeList();i++;continue;}
    closeList();
    out.push("<p>"+parseInline(esc(line))+"</p>");
    i++;
  }
  closeList();
  return out.join("");
}

// 解析结果按内容字符串缓存：历史消息的 markdown 内容不变，命中缓存即可跳过昂贵的
// 重新解析，避免长对话越聊越卡。流式进行中的内容每帧都不同（不断增长），用
// cacheable=false 跳过入缓存，避免海量「部分内容」冲掉历史消息的缓存。
const _mdCache = new Map();
const _MD_CACHE_MAX = 256;
export function renderMarkdown(src, cacheable = true){
  const key = src || "";
  if (cacheable) {
    const hit = _mdCache.get(key);
    if (hit !== undefined) return hit;
  }
  const html = parseMarkdown(key);
  if (cacheable) {
    if (_mdCache.size >= _MD_CACHE_MAX) _mdCache.clear();
    _mdCache.set(key, html);
  }
  return html;
}
