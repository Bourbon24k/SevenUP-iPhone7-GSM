"""HC3 command records: compile the observer and preserve original API forwarding."""

import struct
from .kc import KC
from .kernel_transplant import fast_symbols
from .kernel_chestnut import relocations
from .kernel_base import branch
from .kernel_compile import imported_c
from .kernel_walk import walk

CAVE=0xfffffff006293000
HOOKS={'short':0xfffffff005b9c3f4,'long':0xfffffff005b9c354,'rx':0xfffffff005b9c294,'btn':0xfffffff005b9ffb8,'homer':0xfffffff0077c874c,'acm':0xfffffff006581434,'sks':0xfffffff0062d4148,'bl':0xfffffff00585c7c8}

def apply(source, allocation_source, project, work):
    k=KC(source)
    sy,_=fast_symbols(k)
    original=KC(allocation_source)
    allocation=next(s for s in original.ksegments('com.apple.driver.AppleALSColorSensor')if s['name']=='__TEXT_EXEC')
    assert allocation['addr']==CAVE-0x3000 and CAVE+0x1010<=allocation['addr']+allocation['size']
    imports={'_hc2_printf':sy['_printf'],'_hc2_iolog':sy['_IOLog'],'_hc2_name':sy['__ZNK15IORegistryEntry7getNameEPK15IORegistryPlane'],
             '_hc2_original_short':CAVE+0x1000,'_hc2_original_long':CAVE+0x1008,
             '_hc2_original_rx':CAVE+0xff0,'_hc2_original_btn':CAVE+0xff8,
             '_hc2_original_homer':CAVE+0xfe8,'_hc2_original_acm':CAVE+0xfe0,'_hc2_original_sks':CAVE+0xfd8,'_hc2_original_bl':CAVE+0xfd0,'_hc2_homer_stats':0xfffffff006290630}
    imports['_hc2_property']=sy['__ZN15IORegistryEntry11setPropertyEPKcPvj']
    blob,trace=imported_c(project,CAVE,project.root/'resources/kernel/hc3_button_commands.c',imports,work/'trace','_hc2_short')
    assert len(blob)<=0xfd0
    out=bytearray(k.data);patches=[]
    def write(a,new,reason):
        off=k.offset(a);old=k.read(a,len(new));assert out[off:off+len(new)]==old
        out[off:off+len(new)]=new;patches.append(dict(address=hex(a),offset=off,old=old.hex(),new=new.hex(),reason=reason))
    assert k.read(CAVE,0x1010)==bytes(0x1010)
    write(CAVE,blob,'Read-only command observer, scoped by interface name')
    for name,a in HOOKS.items():
        expected=bytes.fromhex({'short':'e80303aa','long':'ffc300d1','rx':'f657bda9','btn':'f657bda9','homer':'ff8301d1','acm':'ffc302d1','sks':'ff8304d1','bl':'f85fbca9'}[name])
        assert k.read(a,4)==expected
        trampoline=imports['_hc2_original_'+name]
        write(trampoline,expected+branch(trampoline+4,a+4),'Replay native first instruction, then resume unchanged code')
        write(a,branch(a,int(trace['symbols']['_hc2_'+name],16)),'Redirect native entry through observer')
    # Force AppleSEPCredentialManager to use SEP cmd 1 directly (15.8.8 SEP does not have cmd 36)
    write(0xfffffff006585210,bytes.fromhex('4b000014'),'Branch directly to SEP cmd 1 instead of cmd 36')
    write(0xfffffff00658530c,bytes.fromhex('1f2003d5'),'NOP b.ne after cmn w0,#3 so SEP cmd 36 falls back to cmd 1')
    # Downgrade AppleSEPCredentialManager opcode-4 transport from 16.1 enveloped format (28B req / 12B rsp hdr) to 15.6 raw format
    write(0xfffffff0065819d4,bytes.fromhex('0f000014'),'AppleSEPCredentialManager opcode 4: omit 16.1 28B request header')
    write(0xfffffff006581c68,bytes.fromhex('2f000014'),'AppleSEPCredentialManager opcode 4: omit 16.1 12B response header')
    # Downgrade AppleSEPKeyStore cmd 1 (change system secret) from v2 (0x98) -> v1 (0x88) for 15.8.8 SEP compatibility
    # Keep buf1 (x23, [sp,#4]) at base+0x68/0x70 and buf2 ([sp,#8], w22) at base+0x78/0x80; omit v2-only buf3 (x21, w28)
    write(0xfffffff0062e1a84,bytes.fromhex('28008052'),'AppleSEPKeyStore cmd 1 version 2 -> 1')
    write(0xfffffff0062e1aac,bytes.fromhex('1f2003d5'),'AppleSEPKeyStore cmd 1 omit v2-only buf3 ptr x21')
    write(0xfffffff0062e1ab0,bytes.fromhex('1f2003d5'),'AppleSEPKeyStore cmd 1 omit v2-only buf3 len w28')
    write(0xfffffff0062e1abc,bytes.fromhex('e89700b9'),'AppleSEPKeyStore cmd 1 shift output store to [sp,#0x94] (base+0x84)')
    write(0xfffffff0062e1ad8,bytes.fromhex('e89740b9'),'AppleSEPKeyStore cmd 1 shift output load to [sp,#0x94] (base+0x84)')
    # Force AppleSEPKeyStore cmd 15 guard to ALWAYS use V2 legacy layout (15.8.8 SEP never supports V3)
    write(0xfffffff005f86000,bytes.fromhex('10000014'),'AppleSEPKeyStore cmd 15: always branch to V2 legacy constructor')
    # Downgrade AppleSEPKeyStore cmd 74 request from v1 -> v0 for 15.8.8 SEP compatibility
    write(0xfffffff0062e85a4,bytes.fromhex('08008052'),'AppleSEPKeyStore cmd 74 version 1 -> 0')
    write(0xfffffff0062e85c0,bytes.fromhex('f58300b9'),'AppleSEPKeyStore cmd 74 omit v1-only field at sp+0x84')
    # Downgrade AppleSEPKeyStore __DATA_CONST descriptor table entries (cmd 1, cmd 15, cmd 74) to match 15.6/15.8.8 SEP
    write(0xfffffff006ebbfcc,struct.pack('<II',0x88,1),'AppleSEPKeyStore descriptor cmd 1: size 0x98->0x88, ver 2->1')
    write(0xfffffff006ebc3bc,struct.pack('<II',0xd0,2),'AppleSEPKeyStore descriptor cmd 15: size 0xf0->0xd0, ver 3->2')
    write(0xfffffff006ebd458,struct.pack('<I',0),'AppleSEPKeyStore descriptor cmd 74: ver 1->0')
    # Extend only the imported Homer's executable span within its already
    # reserved former ALS allocation. Nothing moves, and no section is changed.
    e=k.kexts['com.apple.driver.AppleHomerDriver'];q=k.offset(e['_PrelinkExecutableLoadAddr'])+32
    found=0
    for _ in range(struct.unpack_from('<I',k.data,q-16)[0]):
        cmd,size=struct.unpack_from('<II',k.data,q)
        if cmd==25 and k.data[q+8:q+24].split(b'\0')[0]==b'__TEXT_EXEC':
            va,vs,fo,fs=struct.unpack_from('<QQQQ',k.data,q+24)
            assert va==allocation['addr'] and fs==vs and va+fs<=CAVE
            newsize=CAVE+0x1010-va
            for off in [q+32,q+48]:
                old=k.data[off:off+8];new=struct.pack('<Q',newsize);out[off:off+8]=new
                patches.append(dict(offset=off,old=old.hex(),new=new.hex(),reason='Extend imported Homer executable span inside reserved allocation'))
            found+=1
        q+=size
    assert found==1
    (work/'kernelcache.raw').write_bytes(out)
    v=KC(work/'kernelcache.raw');assert v.segments==k.segments and v.kexts==k.kexts and v.xml==k.xml and relocations(v)==relocations(k)
    wa,wb=walk(k),walk(v)
    assert [x['address']for x in wa['headers']]==[x['address']for x in wb['headers']] and wa['terminator']==wb['terminator']
    check=bytearray(out)
    for p in patches:check[p['offset']:p['offset']+len(bytes.fromhex(p['old']))]=bytes.fromhex(p['old'])
    assert check==k.data
    return bytes(out), {'patches': patches, 'trace': trace, 'imports': {n:hex(v)for n,v in imports.items()}, 'native_arguments_and_results_forwarded_unmodified': True}
