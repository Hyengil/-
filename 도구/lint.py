# 사용: python3 도구/lint.py [-b] 원고.txt ...
# lint.ps1 을 같은 규칙으로 옮긴 것 (PowerShell 없는 환경용)
import re,sys
import os
T=os.path.join(os.path.dirname(os.path.abspath(__file__)),'')
pats=[]
for l in open(T+'lint_patterns.tsv',encoding='utf-8-sig').read().splitlines():
    if not l.strip() or l.startswith('#'):continue
    p=l.split('\t')
    if len(p)<5:continue
    pats.append((p[0],p[1],p[2],re.compile(p[3]),p[4]))
NE='다까네지나군걸데가니냐야요죠래자마봐어아해게라걸랴오소세'
DE='다 요 어 아 지 네 까 냐 니 라 나 군 게 자 죠 야 해 래 데 걸 고 서 며 면 가 마 세 오 든 대 려 봐 줘 와 돼 워 뭐 함 음 임 님 쇼 거든 는데 잖아 구나 소 랴 렴 께 진 걔 쟤 얘 먼 늘 내 는 로군 니까 더라 다니 라니'.split()
SR=re.compile('[^.!?…]+[.!?…]+[”’]?|[^.!?…]+$')
def run(path,brief=False):
    t=open(path,encoding='utf-8-sig').read().replace('\r\n','\n');L=t.split('\n');iss=[];S=[]
    n0=len(re.findall('[가-힣A-Za-z0-9]',t))
    for i,raw in enumerate(L[1:],2):
        s=raw.strip()
        if not s:continue
        c=s[0];k='narr'
        if s=='***':k='sep'
        elif c in '“"‘\'':k='dlg'
        elif c=='[':k='sys'
        if k!='sep':
            for lv,sc,cat,rx,h in pats:
                if sc in('narr','dlg') and sc!=k:continue
                for m in rx.finditer(raw):iss.append((lv,i,cat,m.group(0),h,s))
        ss=[m.group(0).strip() for m in SR.finditer(s.strip('“”‘’"\'') if k=='dlg' else s)];ss=[x for x in ss if x]
        for x in ss[1:]:
            w=x.rstrip('.!? …”’,')
            if not w:continue
            if k=='narr':
                if x[-1] in '?!…' or len(w)<=3:continue
                if w[-1] not in NE:iss.append(('W',i,'조각문의심',x,'',s))
            elif k=='dlg':
                y=x.rstrip('”’')
                if y.endswith(('!','?')) or y.rstrip('.').endswith('…'):continue
                if not any(w.endswith(e) for e in DE) or w.endswith(('거','것')):iss.append(('W',i,'대사조각의심',x,'',s))
        if k!='narr':S.append((i,'|','brk',''));continue
        for x in ss:
            w=x.rstrip('.!? …”’');kk='other'
            if w and w[-1]=='다' and x.endswith('.'):
                kk='pres'
                if len(w)>1:
                    o=ord(w[-2])
                    if w[-2]!='있' and 0xAC00<=o<=0xD7A3 and (o-0xAC00)%28==20:kk='past'
            S.append((i,x,kk,w[-2:]))
    N=[x for x in S if x[2]!='brk'];n=max(1,len(N))
    def runs(ks):
        r=[];c=[]
        for e in S+[(0,'|','brk','')]:
            if e[2] in ks:c.append(e)
            else:
                if len(c)>=4:r.append(c)
                c=[]
        return r
    da=runs(('past','pres'));pr=runs(('past',))
    same=[S[j] for j in range(2,len(S)) if all(S[j-q][2]!='brk' for q in(0,1,2)) and S[j][3] and S[j][3]==S[j-1][3]==S[j-2][3]]
    e=lambda z:sum(x[1].rstrip('.').endswith(z) for x in N)
    pp=round(100*sum(x[2]=='past' for x in N)/n);rp=round(100*sum(x[2]=='pres' for x in N)/n)
    g=[('글자수',n0,n0>3000),('과거형%',pp,30<=pp<=43),('현재형%',rp,38<=rp<=54),('다4연속',len(da),not da),('과거4연속',len(pr),not pr),('SAME3',len(same),not same),('이다',e('이다'),e('이다')<=10),('있다',e('있다'),e('있다')<=10),('본다',e('본다'),1<=e('본다')<=3),('한참',t.count('한참'),t.count('한참')<=3)]
    print('====',path.split('/')[-1],'  '.join(('O' if z else 'X')+a+'='+str(b) for a,b,z in g),'E',sum(x[0]=='E' for x in iss),'W',sum(x[0]=='W' for x in iss))
    if brief:return
    for r in da:print(' 다%d연속 L%d:'%(len(r),r[0][0]),' / '.join(x[1] for x in r))
    for x in same:print(' SAME3 L%d'%x[0],x[1])
    for x in sorted(iss):print(' [%s] L%d %s: %r → %s | %s'%(x[0],x[1],x[2],x[3],x[4],x[5][:60]))
if __name__=='__main__':
    for p in sys.argv[1:]:
        if p!='-b':run(p,'-b' in sys.argv)
