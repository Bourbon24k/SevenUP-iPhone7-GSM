/* HC3 keeps command snapshots as diagnostic OSData properties on the interface. */
#include <stdint.h>
#include <stddef.h>
typedef uintptr_t U;
extern const char *hc2_name(const void *, const void *);
extern int hc2_printf(const char *, ...);
extern void hc2_iolog(const char *, ...);
extern unsigned char hc2_property(void *,const char *,void *,unsigned);
extern U hc2_original_short(U,U,U,U,U,U,U,U);
extern U hc2_original_long(U,U,U,U,U,U,U,U);
extern U hc2_original_rx(U,U,U,U,U,U,U,U);
extern U hc2_original_btn(U,U,U,U,U,U,U,U);
extern U hc2_original_homer(U,U,U,U,U,U,U,U);
extern U hc2_original_acm(U,U,U,U,U,U,U,U);
extern U hc2_original_sks(U,U,U,U,U,U,U,U);
extern U hc2_original_bl(U,U,U,U,U,U,U,U);
extern int hc2_homer_stats(void *,unsigned,void *,unsigned);
struct Record {
    uint32_t schema,api,command,captured;
    uint64_t length,result;
    unsigned char before[16],after[16];
};
_Static_assert(sizeof(struct Record)==64,"fixed diagnostic record size");
static int equal(const char *a,const char *b) {
    if(!a)return 0;
    while(*a&&*a==*b){a++;b++;}
    return *a==*b;
}
U observe(unsigned api,U a,U b,U c,U d,U e,U f,U g,U h) {
    const char *name=hc2_name((void*)a,0);
    int selected=equal(name,"aop-button")||equal(name,"turtle")||equal(name,"accel")||equal(name,"aop-mesa")||equal(name,"mesa");
    struct Record rec={0};
    if(selected) {
        rec.schema=1;rec.api=api;rec.command=(uint32_t)b;rec.length=d;
        rec.captured=c?(d>16?16:(uint32_t)d):0;
        for(unsigned i=0;i<rec.captured;i++)rec.before[i]=((unsigned char*)c)[i];
    }
    U result=api?hc2_original_long(a,b,c,d,e,f,g,h):hc2_original_short(a,b,c,d,e,f,g,h);
    if(selected) {
        rec.result=result;
        for(unsigned i=0;i<rec.captured;i++)rec.after[i]=((unsigned char*)c)[i];
        char key[]="HC3Log_0_00000000";
        const char hex[]="0123456789abcdef";
        key[7]=(char)('0'+api);
        for(unsigned i=0;i<8;i++)key[9+i]=hex[(rec.command>>(28-i*4))&15];
        unsigned ok=hc2_property((void*)a,key,&rec,sizeof(rec));
        hc2_printf("\x1b[33mHC3 %s api=%u cmd=%x len=%llu result=%llx saved=%u\x1b[0m\n",
                   name,api,(unsigned)b,(unsigned long long)d,(unsigned long long)result,ok);
    }
    return result;
}
U hc2_short(U a,U b,U c,U d,U e,U f,U g,U h){return observe(0,a,b,c,d,e,f,g,h);}
U hc2_long(U a,U b,U c,U d,U e,U f,U g,U h){
    U res=observe(1,a,b,c,d,e,f,g,h);
    const char *name=hc2_name((void*)a,0);
    if(b==0x26 && equal(name,"aop-button")){
        uint32_t dbg=1;
        unsigned char one=1;
        U r28=hc2_original_short(a,0x28,(U)&dbg,4,0,0,0,0);
        U r24=hc2_original_long(a,0x24,(U)&one,1,0,0,0,0);
        struct { uint64_t r28,r24; } act={r28,r24};
        char k[12];
        k[0]='H';k[1]='C';k[2]='3';k[3]='B';k[4]='t';k[5]='n';k[6]='_';k[7]='A';k[8]='c';k[9]='t';k[10]=0;
        hc2_property((void*)a,k,&act,sizeof(act));
    } else if(b==0x01 && (equal(name,"aop-mesa")||equal(name,"mesa"))){
        U r20=hc2_original_long(a,0x20,0,0,0,0,0,0);
        U r21=hc2_original_long(a,0x21,0,0,0,0,0,0);
        struct { uint64_t r20,r21; } act={r20,r21};
        char k[12];
        k[0]='H';k[1]='C';k[2]='3';k[3]='M';k[4]='e';k[5]='s';k[6]='a';k[7]='A';k[8]='c';k[9]='t';k[10]=0;
        hc2_property((void*)a,k,&act,sizeof(act));
    }
    return res;
}
U hc2_rx(U a,U b,U c,U d,U e,U f,U g,U h) {
    const char *name=hc2_name((void*)a,0);
    if(equal(name,"aop-button")||equal(name,"turtle")||equal(name,"aop-mesa")||equal(name,"mesa")||equal(name,"accel")) {
        uint32_t len=b?*(uint32_t*)b:0;
        uint16_t rid=b?*(uint16_t*)((unsigned char*)b+6):0;
        uint64_t cb1=*(uint64_t*)((unsigned char*)a+0xc8);
        uint64_t cb2=*(uint64_t*)((unsigned char*)a+0xb8);
        struct { uint32_t len,rid,flag,pad; uint64_t cb1,cb2; unsigned char data[16]; } rec={0};
        rec.len=len; rec.rid=rid; rec.flag=(uint32_t)c;
        rec.cb1=cb1; rec.cb2=cb2;
        if(b) {
            unsigned n=len>16?16:len;
            for(unsigned i=0;i<n;i++) rec.data[i]=((unsigned char*)b+0x18)[i];
        }
        hc2_property((void*)a,"HC3Rx_Last",&rec,sizeof(rec));
        if(!equal(name,"accel")) {
            hc2_printf("\x1b[36mHC3 RX %s len=%u id=%x flag=%u cb1=%llx cb2=%llx\x1b[0m\n",
                       name,len,rid,(unsigned)c,(unsigned long long)cb1,(unsigned long long)cb2);
        }
    }
    return hc2_original_rx(a,b,c,d,e,f,g,h);
}
U hc2_btn(U a,U b,U c,U d,U e,U f,U g,U h) {
    struct { uint32_t type,pad; uint64_t ts,desc; } rec={0};
    rec.type=(uint32_t)d; rec.ts=(uint64_t)b; rec.desc=(uint64_t)c;
    hc2_property((void*)a,"HC3Btn_Last",&rec,sizeof(rec));
    hc2_printf("\x1b[35mHC3 BTN type=%u\x1b[0m\n",(unsigned)d);
    return hc2_original_btn(a,b,c,d,e,f,g,h);
}
U hc2_homer(U a,U b,U c,U d,U e,U f,U g,U h) {
    U r=hc2_original_homer(a,b,c,d,e,f,g,h);
    const char *name=hc2_name((void*)a,0);
    if(equal(name,"AppleHomerDriver")) {
        struct { int r0,r1,r2,r3; unsigned char e0[4],e1[16],e3[28],e7[48]; } rec={0};
        rec.r0=hc2_homer_stats((void*)a,0xe0,rec.e0,4);
        rec.r1=hc2_homer_stats((void*)a,0xe1,rec.e1,14);
        rec.r2=hc2_homer_stats((void*)a,0xe3,rec.e3,28);
        rec.r3=hc2_homer_stats((void*)a,0xe7,rec.e7,48);
        hc2_property((void*)a,"HC3Homer_Stats",&rec,sizeof(rec));
    } else if(equal(name,"AppleSPUButtonDriver")||equal(name,"aop-button")||equal(name,"turtle")) {
        struct { uint64_t ret,client,opts,arg; } rec={r,b,c,d};
        hc2_property((void*)a,"HC3Open",&rec,sizeof(rec));
    }
    return r;
}
U hc2_acm(U a,U b,U c,U d,U e,U f,U g,U h) {
    unsigned char *in=(unsigned char*)b;
    uint32_t *outlen=(uint32_t*)e;
    if(in && c>=5 && (in[4]==0x24 || in[4]==0x01)) {
        unsigned cmd=in[4];
        uint32_t cap=outlen?*outlen:0;
        U r=hc2_original_acm(a,b,c,d,e,f,g,h);
        uint32_t n=outlen?*outlen:0;
        struct { uint64_t inlen,ret; uint32_t cap,n,w0,w1; } rec={c,r,cap,n,0,0};
        if(d && n>=8) { rec.w0=((uint32_t*)d)[0]; rec.w1=((uint32_t*)d)[1]; }
        char k[12];
        k[0]='H';k[1]='C';k[2]='3';k[3]='A';k[4]='C';k[5]='M';k[6]='_';
        k[7]=(cmd==0x24)?'3':'0';k[8]=(cmd==0x24)?'6':'1';k[9]=0;
        hc2_property((void*)a,k,&rec,sizeof(rec));
        return r;
    }
    return hc2_original_acm(a,b,c,d,e,f,g,h);
}
U hc2_sks(U a,U b,U c,U d,U e,U f,U g,U h) {
    struct { uint64_t b,c,d,ret; uint32_t w[8]; } rec={b,c,d,0,{0}};
    if(d) for(int i=0;i<8;i++) rec.w[i]=((uint32_t*)d)[i];
    char k[12];
    k[0]='H';k[1]='C';k[2]='3';k[3]='S';k[4]='K';k[5]='S';k[6]='_';k[7]='L';k[8]='a';k[9]='s';k[10]='t';k[11]=0;
    hc2_property((void*)a,k,&rec,sizeof(rec));
    uint32_t ver=d?((uint32_t*)d)[20]:0;
    hc2_iolog("HC3SKS c=%x v=%x\n",(unsigned)c,ver);
    U r=hc2_original_sks(a,b,c,d,e,f,g,h);
    rec.ret=r;
    k[7]='D';k[8]='o';k[9]='n';k[10]='e';
    hc2_property((void*)a,k,&rec,sizeof(rec));
    return r;
}
U hc2_bl(U a,U b,U c,U d,U e,U f,U g,U h) {
    U r=hc2_original_bl(a,b,c,d,e,f,g,h);
    const char *ks=(const char*)d,*vs=(const char*)b;
    if(a && vs && ks && ks[0]=='b' && ks[1]=='r' && vs[0]=='v') {
        uint32_t want=(c!=0)?1:0;
        uint32_t *en=(uint32_t*)((unsigned char*)a+0x168);
        if(*en!=want) {
            void *fn=*(void**)((unsigned char*)a+0x110);
            if(fn) {
                typedef U (*call_fn)(void*,void*,U,U);
                call_fn cf=*(call_fn*)(*(unsigned char**)fn+0x80);
                uint32_t arg=want;
                *en=want;
                cf(fn,&arg,0,0);
            }
        }
    }
    return r;
}
