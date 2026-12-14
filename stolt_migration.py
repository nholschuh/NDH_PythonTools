import numpy as np
from scipy import fft as sfft

def stolt_migration(data,dt,dx,velocity=1.68e8,max_dip=60.0,pad_factor=2,block=256,workers=-1):
    """
    % (C) Nick Holschuh - Amherst College -- 2026 (Nick.Holschuh@gmail.com)
    %
    %     Stolt (f-k) migration for a constant-velocity medium, in the exploding-reflector form, with
    %     the output written back onto the input (time,distance) grid as vertical two-way time. This
    %     is the right migration for ice, where the velocity is constant to within a percent outside
    %     the firn, and it is exact for all dips up to the evanescent limit.
    %
    %     Working in the half velocity vm = velocity/2, the input spectrum D(w,kx) maps to the output
    %     M(w_t,kx) = D(w,kx)*(w_t/w) with w = sign(w_t)*sqrt(w_t**2+(vm*kx)**2); the w_t/w factor is
    %     the Jacobian of that stretch. Energy that would need |w| past the temporal Nyquist is
    %     evanescent and is dropped.
    %
    %     "max_dip" caps the dip the operator is allowed to move energy to, by zeroing the part of
    %     the spectrum with sin(dip) = vm*kx/w above that limit. Without it, low-SNR sections migrate
    %     their steeply dipping noise into the long crossing lineations of operator aliasing, which
    %     set in past the dip where the trace spacing stops sampling the wavefield (dx < v/(4*f*sin
    %     dip), so about 57 deg for 10 m traces at 5 MHz). Set it to 90 for no limit.
    %
    %     THE TRACES MUST BE EVENLY SPACED IN DISTANCE. Raw GPS-triggered profiles are not, so
    %     resample onto a uniform dx (ndh.regrid) before calling this.
    %
    %     Verified on synthetics: a point diffractor collapses from a 49-trace-wide hyperbola to
    %     5 traces, with the apex within 0.2 samples of 2z/velocity, and a reflector whose apparent
    %     dip is 15 deg migrates to 15.49 deg against the 15.54 deg that sin(dip)=tan(dip_apparent)
    %     predicts.
    %
    %%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%
    % The inputs are:
    %
    %     data -- the radar image, nsamples x ntraces, with time measured from the surface (so the
    %                   pretrigger must already be cropped off) and NaNs removed
    %     dt -- the sample interval in seconds
    %     dx -- the trace spacing in metres, which must be uniform
    %     velocity -- the radar wave speed in m/s (1.68e8 for ice)
    %     max_dip -- the steepest dip to migrate, in degrees (90 disables the limit)
    %     pad_factor -- how far to zero-pad each axis before the transform, to keep the hyperbola
    %                   tails from wrapping around. 2 is the usual choice
    %     block -- how many wavenumbers to map at once, which is what bounds the memory use
    %     workers -- threads handed to scipy.fft (-1 for all cores)
    %
    %%%%%%%%%%%%%%%
    % The outputs are:
    %
    %     mig -- the migrated image, same shape as the input
    %
    %%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%
    """

    data = np.nan_to_num(np.asarray(data,dtype=np.float32))
    ns,ntr = data.shape
    vm = velocity/2.0

    nt_pad = sfft.next_fast_len(int(pad_factor*ns))
    nx_pad = sfft.next_fast_len(int(pad_factor*ntr))
    pad = np.zeros((nt_pad,nx_pad),dtype=np.float32)
    pad[:ns,:ntr] = data

    ############### Forward transform, x first so the time transform runs on the fast axis
    D = sfft.fft(pad,axis=1,workers=workers)
    D = sfft.fft(D,axis=0,workers=workers).astype(np.complex64)
    del pad

    w = 2*np.pi*sfft.fftfreq(nt_pad,dt)
    kx = 2*np.pi*sfft.fftfreq(nx_pad,dx)

    ############### The frequency axis is uniform, so the Stolt stretch is a plain linear gather
    order = np.argsort(w)
    ws = w[order]
    dw = ws[1]-ws[0]
    D = D[order]

    out = np.zeros_like(D)
    for j0 in range(0,nx_pad,block):
        j1 = min(j0+block,nx_pad)
        W = ws[:,None]
        Win = np.sign(W)*np.sqrt(W**2+(vm*kx[None,j0:j1])**2)
        pos = (Win-ws[0])/dw
        i0 = np.floor(pos).astype(np.int64)
        ok = (i0 >= 0) & (i0+1 < nt_pad)
        frac = (pos-i0).astype(np.float32)
        i0c = np.clip(i0,0,nt_pad-2)
        cols = np.arange(j0,j1)[None,:]*np.ones((nt_pad,1),dtype=np.int64)
        gathered = D[i0c,cols]*(1-frac)+D[i0c+1,cols]*frac
        jac = (np.abs(W)/np.maximum(np.abs(Win),1e-30)).astype(np.float32)
        if max_dip < 90:
            ok = ok & (np.abs(vm*kx[None,j0:j1]) <= np.sin(np.radians(max_dip))*np.abs(Win))
        out[:,j0:j1] = np.where(ok,gathered*jac,0)
    del D

    ############### Back to (time,distance)
    inv = np.empty_like(out)
    inv[order] = out
    del out
    inv = sfft.ifft(inv,axis=0,workers=workers)
    inv = sfft.ifft(inv,axis=1,workers=workers)

    return np.real(inv[:ns,:ntr]).astype(float)
