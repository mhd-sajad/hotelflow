"""WCAG contrast check of the web colour tokens (hotelflow-ui skill). Usage: python3 scripts/check_contrast.py [web/src/index.css]"""
import re,sys
css=open(sys.argv[1] if len(sys.argv) > 1 else "web/src/index.css").read()
def block(sel):
    i=css.index(sel); j=css.index('}',i); return dict(re.findall(r'--([\w-]+):\s*(#[0-9a-f]{6})',css[i:j]))
L=block(":root,"); D=block("[data-theme='dark']")
def lum(h):
    c=[int(h[i:i+2],16)/255 for i in (1,3,5)]
    c=[x/12.92 if x<=0.03928 else ((x+0.055)/1.055)**2.4 for x in c]
    return 0.2126*c[0]+0.7152*c[1]+0.0722*c[2]
def cr(a,b):
    x,y=sorted([lum(a),lum(b)]); return (y+0.05)/(x+0.05)
pairs=[('ink','bg',4.5),('ink','surface',4.5),('ink','surface-2',4.5),('muted','bg',4.5),('muted','surface',4.5),('muted','surface-2',4.5),
('on-primary','primary',4.5),('on-primary','primary-hover',4.5),('ink','primary-soft',4.5),('muted','primary-soft',4.5),('accent-ink','bg',4.5),('accent-ink','surface',4.5),('accent-ink','surface-2',4.5),('accent-ink','primary-soft',4.5),
('primary','bg',4.5),('primary','surface',4.5),
('success-ink','success-soft',4.5),('success-ink','surface',4.5),('success-ink','bg',4.5),('on-success','success',4.5),
('error-ink','error-soft',4.5),('error-ink','surface',4.5),('error-ink','bg',4.5),('on-error','error',4.5),
('line-strong','surface',3),('line-strong','bg',3),('focus','bg',3),('focus','surface',3),('primary','surface',3)]
fail=0
print(f"{'pair':32} light  dark")
for a,b,t in pairs:
    l=cr(L[a],L[b]); d=cr(D[a],D[b]); f='' if l>=t and d>=t else '  <-- FAIL'
    if f: fail+=1
    print(f"{a+' on '+b:32} {l:5.1f} {d:5.1f}{f}")
print('brass on surface (light, never text):',round(cr(L['brass'],L['surface']),2))
sys.exit(1 if fail else 0)
