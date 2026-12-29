import http.server,re,json
IDX=[(10+i,f'المادة ({i})',f'1. نص المادة {i}.<br>2. الفقرة الثانية.') for i in range(1,8)]+[(21,'المادة (3) مكرراً','نص مكرر')]
class H(http.server.BaseHTTPRequestHandler):
    def log_message(s,*a):pass
    def do_GET(s):
        p=s.path;ct='text/html; charset=utf-8';code=200
        if p.endswith('/download'): b=b'%PDF-1.4 mock';ct='application/pdf'
        elif '/legislations/9999' in p: code=403;b=b'no'
        elif p.endswith('modifications'): b=b'<main><h2>x</h2></main>'
        elif p.endswith('related-legislations'): b='<main><h2>x</h2><a href="http://h/ar/legislations/1618">قانون الأحداث</a><a href="http://h/ar/legislations/1541">self</a></main>'.encode()
        else:
            empty='/1547' in p
            data=json.dumps([[i,t,'' if empty and i==13 else x] for i,t,x in IDX],ensure_ascii=False)
            dec='' if empty else '<p>بعد الاطلاع على الدستور</p><p>   المادة الأولى</p><p>يعمل بالقانون المرافق.</p><p>المادة الثانية</p><p>يلغى القانون السابق.</p>'
            b=('''<main><div><h2><span>قانون تجريبي</span></h2></div><div><p>تاريخ إصدار التشريع</p><h4>20 سبتمبر 2021</h4></div><div><p>تاريخ نفاذ التشريع</p><h4>02 فبراير 2022</h4></div>
<div style="display:none"><ul id=ix></ul></div><div>'''+dec+'''</div><div id=c></div><a href="#" id=m style="display:none">حمل أكثر m</a></main><script>
const D=%s;let n=0;function add(){D.slice(n,n+4).forEach(([i,t,x])=>{if(i==11)c.insertAdjacentHTML('beforeend','<h3>الباب الأول: أحكام عامة</h3>');if(i==15)c.insertAdjacentHTML('beforeend','<h4>الفصل الثاني: الدعوى</h4>');c.insertAdjacentHTML('beforeend','<div class="content_" id="item'+i+'"><div class="c_title"><h4>'+t+(i==14?' <span>النصوص السابقة</span>':'')+'</h4></div><div class="text_area"><p>'+x+'</p></div></div>')});n+=4;m.style.display=n<D.length?'inline':'none'}
setTimeout(()=>{ix.innerHTML=D.map(([i,t])=>'<li><a href="#item'+i+'">'+t+'</a></li>').join('');add();m.onclick=e=>{e.preventDefault();setTimeout(add,300)}},800)</script>'''%data).encode()
        s.send_response(code);s.send_header('content-type',ct);s.end_headers();s.wfile.write(b)
http.server.ThreadingHTTPServer(('127.0.0.1',8099),H).serve_forever()
