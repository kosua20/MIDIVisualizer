import struct, numpy as np, sys
def read(path):
    b=open(path,'rb').read(); o=8; ver=struct.unpack_from('<I',b,4)[0]
    def u(fmt):
        nonlocal o; r=struct.unpack_from(fmt,b,o); o+=struct.calcsize(fmt); return r
    u('<3f'); u('<12f'); u('<5f'); u('<12f'); u('<f'); u('<2f'); u('<2f')
    (n,)=u('<I'); o+=5*n*4
    e,c=u('<II'); o+=e*c*4
    (nm,)=u('<I'); o+=nm*(32 if ver>=4 else 20)
    if ver>=4:   # textures: mean, then two PNG
        (nt,)=u('<I')
        for _ in range(nt):
            u('<f')
            for _ in range(2):
                (n,)=u('<I'); o+=n
    (k,)=u('<I'); out=[]
    for _ in range(k):
        g,fr,mask,mat=u('<IIII'); lo,hi=u('<II'); (cnt,)=u('<I')
        uv=u('<I')[0] if ver>=4 else 0; st=12 if uv else 6
        a=np.frombuffer(b,'<f4',cnt*st,o).reshape(-1,st); o+=cnt*4*st
        out.append(dict(g=g,front=fr,mask=mask,mat=mat,rng=(lo,hi),v=a[:,:3].copy()))
    return out
if __name__=='__main__':
    M=read(sys.argv[1])
    for m in M:
        if m['g']==4 and m['rng'][0]==0:
            v=m['v']; # mod: x, y_up, z_back -> model z=y*35+33, y=z*35
            print('hammer mat',m['mat'],'model y',(v[:,2]*35).min().round(1),(v[:,2]*35).max().round(1),'z',(v[:,1]*35+33).min().round(1),(v[:,1]*35+33).max().round(1))
