"""Visible copy button with browser clipboard fallback; no external scripts."""
from html import escape


def copy_html(text, label="相談文を一発コピー"):
    # Escape text for textarea context, not JavaScript. Leading newline prevents
    # HTML's textarea initial newline stripping from altering the payload.
    return '''<!doctype html><html lang="ja"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><style>
body{margin:0;font:15px -apple-system,BlinkMacSystemFont,sans-serif}button{padding:10px 15px;border:1px solid #2563eb;border-radius:8px;background:#2563eb;color:white;font-size:16px;font-weight:600;cursor:pointer}textarea{position:fixed;left:0;top:0;width:1px;height:1px;opacity:0;pointer-events:none}#status{font-size:13px;color:#64748b;margin-left:8px}</style>
<button id="copy" type="button">''' + escape(str(label)) + '''</button><span id="status" role="status" aria-live="polite"></span><textarea id="payload" readonly tabindex="-1">\n''' + escape(str(text)) + '''</textarea><script>
const b=document.getElementById('copy'), p=document.getElementById('payload'), s=document.getElementById('status');
function fallback(){try{p.focus();p.select();p.setSelectionRange(0,p.value.length);return document.execCommand('copy')}catch(e){return false}}
b.addEventListener('click',async()=>{let ok=false;try{if(navigator.clipboard && window.isSecureContext){await navigator.clipboard.writeText(p.value);ok=true}}catch(e){}if(!ok)ok=fallback();s.textContent=ok?'コピーしました。ChatGPTに貼り付けてください。':'コピーできません。下の標準コピーをお試しください。';});
</script></html>'''


def consultation(st, label, text, next_step=''):
    import streamlit.components.v1 as components
    payload=f'操作: {label}\n次の操作（参考）: {next_step}\n'+text
    st.markdown('**'+label+'**')
    components.html(copy_html(payload,label+'｜一発コピー'), height=100, scrolling=False)
    with st.expander(label+'（標準コピー・手動コピー用）'):
        st.code(payload, language=None)
