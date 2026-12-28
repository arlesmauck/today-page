/* Illustrated page themes: draws the scene for body[data-theme] and keeps it in
 * step with the sun. Colors come from themes.css, so changing data-phase
 * recolors the drawing without redrawing it. Artwork uses a 1600-wide canvas. */
(() => {
const body = document.body;
const scene = document.querySelector('.scene');
if (!scene) return;

// Seeded, so stars, windows and trees land in the same place on every load
let seed = body.dataset.theme === 'daybreak' ? 7 : 11;
const rnd = () => (seed = (seed * 16807) % 2147483647) / 2147483647;
const R = (n, draw) => Array.from({length: n}, (_, i) => draw(i)).join('');

// ── Artwork ─────────────────────────────────────────────────────────────────
// Daybreak
const peak=(x,y,w,b)=>{const h=b-y,z=[[0,0],[.05,.2],[-.03,.38],[.09,.6],[.02,.8],[.12,1]].map(p=>[x+p[0]*w,y+p[1]*h]),P=a=>a.map(p=>p.map(Math.round).join()).join(' ');
 const L=t=>[x-w*.5*t,y+h*t],Q=t=>[x+w*.5*t,y+h*t];
 return `<polygon fill="var(--lit)" points="${P([[x,y],L(.45),[x-w*.29,y+h*.52],L(1),z[5]])}"/><polygon fill="var(--shade)" points="${P([...z,Q(1),[x+w*.27,y+h*.6],Q(.42)])}"/><polygon fill="var(--snow)" points="${P([[x,y],L(.3),[x-w*.09,y+h*.25],[x-w*.06,y+h*.38],z[1],[x+w*.05,y+h*.28],Q(.2)])}"/>`};
const ridge=(b,a,s,f)=>{let d='M0 640';for(let x=0;x<=1600;x+=16)d+=`L${x} ${Math.round(b-a*(1-Math.abs(Math.sin(x/s+f)))-a*.35*(1-Math.abs(Math.sin(x/s*2.7+f*3))))}`;return d+'L1600 660L0 660Z'};
const tree=(x,y,h)=>`<path d="M${x} ${y-h}l${h*.13} ${h*.32}h-${h*.05}l${h*.12} ${h*.3}h-${h*.06}l${h*.13} ${h*.42}h-${h*.54}l${h*.13} -${h*.42}h-${h*.06}l${h*.12} -${h*.3}h-${h*.05}z"/>`;
const svg=(vb,s,par='xMidYMax slice')=>`<svg viewBox="${vb}" preserveAspectRatio="${par}">${s}</svg>`;

// Shared sky: gradient, stars, and a sun placed by --sx/--sy
const sky=(id,x=1010,h=660)=>`<defs><linearGradient id="${id}" x2="0" y2="1"><stop stop-color="var(--s1)"/><stop offset=".45" stop-color="var(--s2)"/><stop offset=".72" stop-color="var(--s3)"/></linearGradient></defs><rect x="-900" y="-1600" width="3400" height="1602" fill="var(--s1)"/><rect width="1600" height="${h}" fill="url(#${id})"/><g fill="#fff" style="opacity:var(--stars)">${R(80,()=>`<circle cx="${rnd()*1600|0}" cy="${rnd()*320|0}" r="${(rnd()*1.6+.5).toFixed(1)}"/>`)}</g>${[170,115,78].map((r,i)=>`<circle cx="${x}" r="${r}" fill="var(--halo)" opacity="${.16+i*.1}" style="cy:var(--sy);cx:var(--sx)"/>`).join('')}<circle cx="${x}" r="48" fill="var(--sun)" style="cy:var(--sy);cx:var(--sx)"/>`;
const rect=(x,y,w,h,f,o='')=>`<rect x="${x}" y="${y}" width="${w}" height="${h}" fill="${f}" ${o}/>`;
// Windowsill
const leaf=(x,y,a,s,f)=>`<path transform="translate(${x} ${y}) rotate(${a}) scale(${s})" d="M0 0C-26-22-26-62 0-92C26-62 26-22 0 0Z" fill="${f}"/>`;
const sill=()=>svg('0 0 900 578',`<defs><linearGradient id="wk" x2="0" y2="1"><stop stop-color="var(--s1)"/><stop offset=".55" stop-color="var(--s2)"/><stop offset=".85" stop-color="var(--s3)"/></linearGradient><clipPath id="wc"><rect x="262" y="42" width="556" height="500"/></clipPath><radialGradient id="lg"><stop stop-color="#ffd98c" stop-opacity=".75"/><stop offset="1" stop-color="#ffd98c" stop-opacity="0"/></radialGradient></defs>
<rect x="236" y="16" width="608" height="562" fill="var(--framesh)"/><rect x="230" y="10" width="608" height="568" fill="var(--frame)"/>
<g clip-path="url(#wc)"><rect x="262" y="42" width="556" height="500" fill="url(#wk)"/><g fill="#fff" style="opacity:var(--stars)">${R(40,()=>`<circle cx="${262+rnd()*556|0}" cy="${42+rnd()*260|0}" r="${(rnd()*1.4+.5).toFixed(1)}"/>`)}</g>${[120,78].map((r,i)=>`<circle cx="450" r="${r}" fill="var(--halo)" opacity="${.22+i*.14}" style="cy:var(--sy)"/>`).join('')}<circle cx="450" r="40" fill="var(--sun)" style="cy:var(--sy)"/>
<path d="M262 400Q360 330 470 372T700 340T820 362V560H262Z" fill="var(--h1)"/><path d="M262 446Q400 392 540 440T820 410V560H262Z" fill="var(--h2)"/><g fill="var(--h3)"><path d="M262 506Q440 462 600 494T820 476V560H262Z"/><path d="M636 494V430h10v64z"/><circle cx="641" cy="398" r="44"/><circle cx="612" cy="418" r="28"/><circle cx="672" cy="420" r="30"/><path d="M330 486V452h7v34z"/><ellipse cx="333" cy="432" rx="17" ry="40"/><path d="M372 484V460h6v24z"/><ellipse cx="375" cy="442" rx="13" ry="31"/></g></g>
<path d="M262 42H818V56H276V542H262Z" fill="var(--framesh)"/><rect x="531" y="42" width="18" height="500" fill="var(--frame)"/><rect x="549" y="42" width="6" height="500" fill="var(--framesh)"/><rect x="262" y="272" width="556" height="18" fill="var(--frame)"/><rect x="262" y="290" width="556" height="6" fill="var(--framesh)"/>
<path d="M700 0H862Q856 200 872 380T850 560Q812 548 790 560Q800 430 770 320T700 0Z" fill="var(--cloth)" opacity=".93"/><g fill="none" stroke="var(--framesh)" stroke-width="5" opacity=".6"><path d="M742 4Q772 180 806 330T816 552M790 4Q800 190 834 350T836 556M828 4Q826 190 852 370"/></g><rect x="200" y="-6" width="690" height="9" rx="4" fill="var(--ink)"/><circle cx="198" cy="-2" r="10" fill="var(--ink)"/><circle cx="891" cy="-2" r="10" fill="var(--ink)"/>
<circle cx="88" cy="400" r="250" fill="url(#lg)" style="opacity:var(--lamp)"/><path d="M84 440h9v120h-9z" fill="#2c3f52"/><path d="M52 578q0-20 36-20t36 20z" fill="#2c3f52"/><path d="M54 350h68l34 96H20z" fill="#e9a93f"/><path d="M54 350h22L58 446H20z" fill="#f7c566"/><path d="M54 350h68l34 96H20z" fill="#fff1b8" style="opacity:var(--lamp)"/>
${rect(148,554,150,24,'#b8402f')}${rect(148,554,14,24,'#8c2c26')}${rect(156,532,128,22,'#2f6b74')}${rect(268,532,16,22,'#f3e4c8')}${rect(150,508,136,24,'#e6b04a')}${rect(150,508,12,24,'#bf8730')}
<g fill="none" stroke="#fff" stroke-width="7" stroke-linecap="round" opacity=".6" class="steam"><path d="M392 470q-15-20 0-38t0-40M418 474q-15-18 0-34t0-34"/></g><path d="M440 508q42-4 42 25t-46 27" fill="none" stroke="#24566b" stroke-width="12"/><path d="M362 492h84v58q0 28-28 28h-28q-28 0-28-28z" fill="#2f7187"/><path d="M362 492h24v86q-24-3-24-28z" fill="#5a9fb0"/><ellipse cx="404" cy="492" rx="42" ry="9" fill="#24566b"/><ellipse cx="404" cy="493" rx="34" ry="6" fill="#4b2a20"/>
${[[-62,1.1],[62,1.05],[-36,1.4],[38,1.35],[-14,1.6],[15,1.5]].map((l,i)=>leaf(646,500,l[0],l[1],i%2?'#2c6b4c':'#4b9562')).join('')}<path d="M590 494h112l-14 84h-84z" fill="#d2603f"/><path d="M590 494h34l4 84h-24z" fill="#ec8a62"/><path d="M582 482h128v22H582z" fill="#dd6f4b"/><path d="M582 504h128v6H588z" fill="#a2432e"/>`,'xMidYMax meet');
// Lighthouse
const wave=(y,a,f,s)=>{let d=`M0 ${y}`;for(let x=0;x<1600;x+=s)d+=`q${s/4} ${-a} ${s/2} 0t${s/2} 0`;return `<path d="${d}V700H0Z" fill="${f}"/>`};
const light=()=>svg('0 0 1600 680',`${sky('ls',720)}<defs><linearGradient id="bl"><stop stop-color="#fff3b8" stop-opacity="0"/><stop offset="1" stop-color="#fff3b8" stop-opacity=".5"/></linearGradient><linearGradient id="br"><stop stop-color="#fff3b8" stop-opacity=".85"/><stop offset="1" stop-color="#fff3b8" stop-opacity="0"/></linearGradient></defs>
<g fill="var(--foam)" opacity=".42"><path d="M1150 214q50-30 104-10q40-36 100-8q66-6 90 18z"/><path d="M430 330q36-20 72-8q30-22 76-4q42-2 54 12z"/></g>
<path d="M0 440V402Q90 366 190 388T400 412L470 440Z" fill="var(--isle)"/><rect y="438" width="1600" height="260" fill="var(--w1)"/>
<g fill="var(--foam)" style="opacity:var(--glit)">${R(15,i=>{const w=150-i*4+rnd()*50;return `<rect x="${720-w/2+(rnd()-.5)*50|0}" y="${446+i*9}" width="${w|0}" height="3.5" rx="2" opacity="${(.8-i*.035).toFixed(2)}"/>`})}</g>
<g style="opacity:var(--beam)"><g class="beam"><path d="M1010 140L-260 20V250L1010 152Z" fill="url(#bl)"/><path d="M1010 140L2000 60V230L1010 152Z" fill="url(#br)"/></g></g>
<path d="M850 478L882 420L930 402L962 372Q1180 340 1330 352T1600 318V560H850Z" fill="var(--rs)"/><path d="M850 478L882 420L930 402L962 372L990 398L972 440L1000 500H850Z" fill="var(--rl)"/><path d="M1090 390L1130 420L1118 470L1160 520H1060L1080 450ZM1290 380L1340 430L1330 500H1270L1300 440Z" fill="var(--rl)" opacity=".7"/><path d="M955 378Q1180 334 1330 346T1600 310V350Q1460 372 1350 374T1130 384T985 394Z" fill="var(--grass)"/>
<path d="M1096 310h130v58h-130z" fill="var(--ts)"/><path d="M1096 310h44v60h-44z" fill="var(--tl)"/><path d="M1084 312L1118 270H1206L1240 312Z" fill="var(--roof)"/><path d="M1186 252h16v30h-16z" fill="var(--reds)"/><path d="M1160 328h18v20h-18zM1194 328h18v20h-18z" fill="#ffd98a"/>
<path d="M984 176H1036L1054 376H966Z" fill="var(--ts)"/><path d="M984 176H1008L1000 376H966Z" fill="var(--tl)"/>${[[196,40],[276,40],[352,24]].map(([y,h])=>{const L=v=>984-(v-176)*.09,Q=v=>1036+(v-176)*.09;return `<path d="M${L(y)} ${y}H${Q(y)}L${Q(y+h)} ${y+h}H${L(y+h)}Z" fill="var(--reds)"/><path d="M${L(y)} ${y}H${1007-(y-176)*.04}L${1007-(y+h-176)*.04} ${y+h}H${L(y+h)}Z" fill="var(--red)"/>`}).join('')}
<path d="M970 164h80v13h-80z" fill="var(--roof)"/><path d="M990 128h40v36h-40z" fill="#ffe9a0"/><path d="M990 128h5v36h-5zM1008 128h4v36h-4zM1025 128h5v36h-5z" fill="var(--roof)"/><path d="M982 130Q1010 86 1038 130Z" fill="var(--red)"/><path d="M1012 108Q1030 114 1038 130H1012Z" fill="var(--reds)"/><circle cx="1010" cy="102" r="5" fill="var(--roof)"/><circle cx="1010" cy="146" r="54" fill="#fff3b8" style="opacity:calc(var(--beam)*.5)"/>
${wave(500,9,'var(--w2)',200)}<g transform="translate(560 420)"><path d="M0 78H92L76 100H18Z" fill="var(--reds)"/><path d="M46 0V72H2Q34 44 46 0Z" fill="var(--tl)"/><path d="M52 12V72H88Q72 40 52 12Z" fill="var(--ts)"/><path d="M47 -4h4v82h-4z" fill="var(--roof)"/></g>
${wave(538,11,'var(--w3)',267)}<g fill="none" stroke="var(--foam)" stroke-width="3" stroke-linecap="round" opacity=".45">${R(16,()=>`<path d="M${rnd()*1500|0} ${548+rnd()*26|0}q22-9 44 0"/>`)}</g>${wave(586,13,'var(--w4)',320)}<g fill="none" stroke="var(--foam)" stroke-width="3" stroke-linecap="round" opacity=".28">${R(12,()=>`<path d="M${rnd()*1500|0} ${600+rnd()*24|0}q30-11 60 0"/>`)}</g>${wave(642,14,'var(--bg)',400)}<rect y="690" width="1600" height="40" fill="var(--bg)"/>
<g class="gulls" fill="none" stroke="var(--hc)" stroke-width="4" stroke-linecap="round"><path d="M820 214q14-15 25 0q11-15 25 0M870 252q10-11 18 0q8-11 18 0"/></g>`);
// Rooftops
const block=(x,y,w,f,wi,p=.5)=>rect(x,y,w,700-y,f)+(wi?R(Math.floor((590-y)/30),r=>R(Math.floor((w-16)/22),c=>rnd()<p?rect(x+12+c*22,y+16+r*30,10,15,'var(--win)','opacity=".85"'):'')):'');
const roofs=()=>{let far='',mid='';for(let x=-20;x<1600;){const w=60+rnd()*80|0,y=(x<700?390:330)+rnd()*90|0;far+=block(x,y,w,'var(--b1)');if(rnd()<.35)far+=rect(x+w/2-2,y-34,4,36,'var(--b1)');x+=w}
for(let x=-30;x<1620;){const w=110+rnd()*90|0,y=440+rnd()*70|0;mid+=block(x,y,w,'var(--b2)',1,.42);mid+=rect(x+18,y-16,26,18,'var(--b2)');x+=w+(rnd()<.3?14:0)}
return svg('0 0 1600 680',`${sky('rs',760)}<g fill="var(--b1)"><path d="M1236 340V250h14V200h10V130h5v70h10v50h14v90z"/></g>${far}${mid}
${rect(1120,430,300,260,'var(--b3)')}${rect(1330,430,90,260,'var(--b3s)')}${rect(1106,416,328,18,'var(--b3s)')}${R(4,r=>R(5,c=>rect(1146+c*36,456+r*44,18,28,rnd()<.6?'var(--win)':'var(--b3s)')))}
${rect(-10,480,330,220,'var(--b3)')}${rect(-10,466,344,18,'var(--b3s)')}${R(3,r=>R(7,c=>rect(22+c*42,506+r*42,20,26,rnd()<.5?'var(--win)':'var(--b3s)')))}
<g stroke="var(--dark)" stroke-width="9" fill="none"><path d="M914 640L930 466M1066 640L1050 466M922 560L1056 490M1058 560L924 490M990 466V640"/></g><path d="M914 300H1066V470H914Z" fill="var(--woods)"/><path d="M914 300H984V470H914Z" fill="var(--wood)"/><g stroke="var(--dark)" stroke-width="4" opacity=".65"><path d="M914 332H1066M914 384H1066M914 436H1066"/></g><path d="M904 302Q950 250 990 232Q1030 250 1076 302Z" fill="var(--b3s)"/><path d="M904 302Q950 250 990 232L978 302Z" fill="var(--b3)"/><path d="M906 464h168v12H906z" fill="var(--dark)"/>
<path d="M480 540h54v90h-54z" fill="var(--bg)"/><path d="M470 526h74v16h-74z" fill="var(--stones)"/><path d="M484 502h14v26h-14zM514 502h14v26h-14z" fill="var(--stone)"/><path d="M1240 560h74v80h-74z" fill="var(--bg)"/><path d="M1230 546h94v16h-94z" fill="var(--stones)"/><path d="M1268 470h5v80h-5zM1240 484h62v5h-62zM1250 502h42v5h-42z" fill="var(--dark)"/>
<path d="M534 556Q720 600 914 548" fill="none" stroke="var(--dark)" stroke-width="3"/><path d="M590 568l46 6-3 46-44-6zM656 577h34v52h-34zM780 573l48-7 3 40-46 7z" fill="var(--stone)"/><path d="M706 578l54-3 3 34-55 3z" fill="var(--halo)"/>
<g fill="var(--dark)"><path d="M836 624C828 590 842 566 856 560L853 540L864 549H874L884 540L883 562C886 572 880 578 877 582C886 598 890 612 888 624ZM836 624Q800 628 806 598Q808 588 815 592Q812 612 840 610Z"/></g><path d="M861 556h4v4h-4zM872 556h4v4h-4z" fill="var(--win)"/>
${rect(0,622,1600,60,'var(--bg)')}${rect(0,622,1600,16,'var(--stone)')}${rect(0,638,1600,7,'var(--stones)')}${R(54,i=>rect(6+i*30,645,15,17,'var(--stone)'))}${rect(0,662,1600,7,'var(--stones)')}`)};
// Canyon
const mesa=(x,y,w,base,tw=.35)=>{const h=base-y,ty=y+h*.58,l=x-w/2,r=x+w/2,m=x+w*.08,P=a=>a.map(p=>p.map(Math.round).join()).join(' ');
return `<polygon fill="var(--tal)" points="${P([[l,ty],[r,ty],[r+w*tw,base],[l-w*tw,base]])}"/><polygon fill="var(--tals)" points="${P([[m,ty],[r,ty],[r+w*tw,base],[m+w*.1,base],[m-w*.03,ty+h*.2]])}"/><polygon fill="var(--l)" points="${P([[l+w*.03,y+h*.05],[l+w*.12,y],[r-w*.1,y],[r,y+h*.06],[r,ty+4],[l,ty+4]])}"/><polygon fill="var(--d)" points="${P([[m,y],[r-w*.1,y],[r,y+h*.06],[r,ty+4],[m+w*.06,ty+4],[m-w*.03,y+h*.4],[m+w*.04,y+h*.2]])}"/><g fill="var(--d)" opacity=".5">${[.18,.33,.62].map((q,i)=>`<polygon points="${P([[l+w*q,y+h*(.12+i*.04)],[l+w*q+w*.035,y+h*.2],[l+w*q+w*.012,y+h*(.34+i%2*.16)]])}"/>`).join('')}</g>`};
const cactus=(x,y,s)=>`<g transform="translate(${x} ${y}) scale(${s})" fill="none" stroke-linecap="round" stroke-linejoin="round"><g stroke="var(--cact)" stroke-width="26"><path d="M0 20V-170"/><path d="M0-60H-46V-112M0-84H46V-138" stroke-width="20"/></g><g stroke="var(--cactl)" stroke-width="5"><path d="M-7 10V-168M-52-66V-110M40-90V-136"/></g></g>`;
const canyon=()=>svg('0 0 1600 680',`${sky('cs',820)}<path d="M0 470V430H120L150 404H330L352 440H520L545 420H640L668 452H900L930 410H1130L1160 446H1600V540H0Z" fill="var(--m1)"/>
<g fill="var(--sun)" opacity=".45"><path d="M1120 176q50-28 100-10q50-32 110-6q50-4 76 16z"/><path d="M560 300q30-16 60-6q34-20 76-2q32 0 44 8z"/></g>
${mesa(1010,300,120,560,.5)}${mesa(1290,226,330,580,.28)}${mesa(620,366,150,560,.45)}${mesa(210,372,290,580,.25)}
<path d="M0 556Q300 520 640 548T1200 540T1600 530V700H0Z" fill="var(--sand)"/><path d="M700 545Q820 552 780 580T900 630T760 700H1120Q1010 640 930 606T850 545Z" fill="var(--s3)" opacity=".35"/><path d="M0 600Q240 570 520 604T1010 612T1600 580V700H0Z" fill="var(--tal)"/>
${cactus(1180,610,.75)}${cactus(1440,630,1.25)}${cactus(690,618,.62)}${cactus(330,634,.9)}<g fill="var(--cact)">${R(14,i=>`<path transform="translate(${40+i*115+rnd()*50|0} ${618+rnd()*16|0}) scale(${(.6+rnd()*.6).toFixed(2)})" d="M0 0L-24-20L-10-14L-14-34L0-18L10-38L10-14L26-22Z"/>`)}</g><path d="M0 650Q260 622 560 648T1100 646T1600 630V700H0Z" fill="var(--t1)"/><rect y="690" width="1600" height="40" fill="var(--t1)"/>`);
const strata=()=>{const f=['t2','t3','t4','t5','bg'],P=(v,c,o='')=>`<path d="M0 ${v}Q200 ${v-9} 420 ${v+2}T860 ${v-4}T1260 ${v+5}T1600 ${v-3}V1001H0Z" fill="var(--${c})"${o}/>`;return `<svg viewBox="0 0 1600 1000" preserveAspectRatio="none"><rect width="1600" height="1000" fill="var(--t1)"/>${[345,480,610,770,905].map((v,i)=>P(v,f[i])+P(v+22,'t1',' opacity=".5"')+P(v+31,f[i])).join('')}</svg>`};
const daybreak=()=>svg('0 0 1600 640',`<defs><linearGradient id="sky" x2="0" y2="1"><stop stop-color="var(--s1)"/><stop offset=".48" stop-color="var(--s2)"/><stop offset=".8" stop-color="var(--s3)"/></linearGradient></defs><rect x="-900" y="-1600" width="3400" height="1602" fill="var(--s1)"/><rect width="1600" height="640" fill="url(#sky)"/><g fill="#fff" style="opacity:var(--stars)">${R(90,()=>`<circle cx="${620+rnd()*980|0}" cy="${rnd()*330|0}" r="${(rnd()*1.7+.5).toFixed(1)}"/>`)}</g>${[190,130,88].map((r,i)=>`<circle cx="1010" r="${r}" fill="var(--halo)" opacity="${.16+i*.1}" style="cy:var(--sy);cx:var(--sx)"/>`).join('')}<circle cx="1010" r="56" fill="var(--sun)" style="cy:var(--sy);cx:var(--sx)"/><g fill="var(--snow)" opacity=".4"><path d="M1180 190q40-26 84-10q36-30 86-6q60-8 80 16z"/><path d="M640 268q30-18 60-7q30-20 70-3q40-3 52 10z"/></g>${peak(180,330,520,600)}${peak(1480,270,620,600)}${peak(760,340,440,600)}${peak(500,250,640,600)}${peak(1230,320,520,600)}<path d="${ridge(520,62,150,1)}" fill="var(--r1)"/><path d="${ridge(565,56,115,2.2)}" fill="var(--r2)"/><g fill="var(--r2)">${R(46,i=>tree(i*36+rnd()*20,568+rnd()*12,38+rnd()*34))}</g><path d="${ridge(610,30,210,.4)}" fill="var(--r3)"/><g fill="var(--r3)">${R(34,i=>tree(i*50+rnd()*26,625,60+rnd()*62))}</g><path d="M0 622Q400 596 800 618T1600 608V660H0Z" fill="var(--bg)"/><rect x="-900" y="634" width="3400" height="80" fill="var(--bg)"/><g fill="var(--bg)">${R(9,i=>tree(i*36-10,640,90+rnd()*90))}${R(9,i=>tree(1330+i*36,640,80+rnd()*100))}</g>`);

// panel: viewBox framing the focal point when the scene is a tall side panel
// whole: never crop the drawing to fill the panel's width
const SCENES = {
    daybreak: {draw: daybreak, panel: '640 150 720 490'},
    windowsill: {draw: sill, panel: '10 -14 890 592', bannerFit: 'xMaxYMax meet', whole: true},
    lighthouse: {draw: light, panel: '510 90 660 580', banner: '0 80 1600 600'},
    rooftops: {draw: roofs, panel: '470 200 640 470'},
    canyon: {draw: canyon, panel: '560 190 900 480', ground: strata},
};
const theme = SCENES[body.dataset.theme];
if (!theme) return;

scene.innerHTML = theme.draw();
if (theme.ground) document.querySelector('.theme-ground').innerHTML = theme.ground();

// ── Layout ──────────────────────────────────────────────────────────────────
// Wide screens: the header is a side panel and the weather sits in it.
// Narrow screens: the header is a banner and the weather returns to its column.
const drawing = scene.firstElementChild;
const header = document.querySelector('header');
const weather = document.querySelector('.weather-card');
const leftColumn = document.querySelector('.left-col');
const banner = theme.banner || drawing.getAttribute('viewBox');
const wide = window.matchMedia('(min-width: 1000px)'); // same breakpoint as themes.css

// Forecast columns are narrow: let the one long word break where a reader would
weather.querySelectorAll('.forecast-desc').forEach(el => {
    el.textContent = el.textContent.trim().replace(/thunder(?=storm)/i, '$&\u00ad');
});

function applyLayout() {
    if (wide.matches) header.append(weather);
    else leftColumn.prepend(weather);
    drawing.setAttribute('viewBox', wide.matches ? theme.panel : banner);
    fitScene();
}

function fitScene() {
    let fit = theme.bannerFit || 'xMidYMax slice';
    if (wide.matches) {
        // Always span the panel: a short window crops the sky, a tall one extends it
        const [, , width, height] = theme.panel.split(' ').map(Number);
        const short = scene.clientWidth / scene.clientHeight > width / height;
        fit = short && !theme.whole ? 'xMidYMax slice' : 'xMidYMax meet';
    }
    drawing.setAttribute('preserveAspectRatio', fit);
}
applyLayout();
wide.addEventListener('change', applyLayout);
new ResizeObserver(fitScene).observe(scene);

// ── Time of day ─────────────────────────────────────────────────────────────
const sunrise = Number(body.dataset.sunrise);
const sunset = Number(body.dataset.sunset);

function minuteOfDay() {
    const now = new Date();
    try {
        const parts = new Intl.DateTimeFormat('en-US', {
            timeZone: body.dataset.timezone, hour: 'numeric', minute: 'numeric', hourCycle: 'h23',
        }).formatToParts(now);
        const value = type => Number(parts.find(p => p.type === type).value);
        return value('hour') * 60 + value('minute');
    } catch {
        return now.getHours() * 60 + now.getMinutes();
    }
}

// Keep in step with phase_at() in src/themes.py
function phaseAt(minute) {
    if (minute >= sunrise - 45 && minute < sunrise + 105) return 'dawn';
    if (minute >= sunset - 75 && minute < sunset + 40) return 'dusk';
    return minute >= sunrise && minute < sunset ? 'day' : 'night';
}

function applyPhase() {
    const phase = phaseAt(minuteOfDay());
    if (body.dataset.phase !== phase) body.dataset.phase = phase;
}
applyPhase();
// Fade between phases from here on, but not on the first paint
requestAnimationFrame(() => requestAnimationFrame(() => body.classList.add('theme-ready')));
setInterval(applyPhase, 60000);
document.addEventListener('visibilitychange', () => { if (!document.hidden) applyPhase(); });
})();
