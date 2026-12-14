import numpy as np
from scipy.ndimage import median_filter

def direct_arrival_align(data,window=0,iterations=3,max_lag=80,target=0,taper=20,
                         reference=0,smooth=0,min_corr=0.9,return_shifted=1):
    """
    % (C) Nick Holschuh - Amherst College -- 2026 (Nick.Holschuh@gmail.com)
    %
    %     Finds the direct arrival on EVERY trace by cross-correlation and shifts them all onto a
    %     common datum. This is for a system whose trigger is not stable: picking the arrival trace
    %     by trace with an argmax is far too noisy (the wavelet is clipped and the peak wanders by
    %     several samples), and assuming a fixed hardware pretrigger throws away a real jitter.
    %     Correlating each trace against a stacked reference uses the whole wavelet rather than one
    %     sample of it, so the estimate is stable to a fraction of a sample.
    %
    %     The reference is built by iteration: stack the traces, correlate everything against that
    %     stack, re-stack the aligned traces, repeat. A first stack over jittered traces is smeared,
    %     which biases the first pass towards zero shift; two or three iterations converge.
    %
    %     Only the RELATIVE alignment comes out of the correlation. The absolute datum is set from
    %     the envelope peak of the final, aligned reference wavelet, so it is measured rather than
    %     assumed -- but note it is a peak, not a first break, so it carries the wavelet rise. For a
    %     bistatic system the transmit instant is this arrival minus offset/c (see the DELORES
    %     loader), and it is that, not this, which NMO should be referenced to.
    %
    %     Shifts are applied as a Fourier phase ramp, so they are sub-sample and band-limited. The
    %     shift is circular: samples pushed off one end reappear at the other. Shifts are a handful
    %     of samples and the wrap lands in the pretrigger, which gets cropped, but do not use this
    %     on a record whose two ends both carry signal you care about.
    %
    %%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%
    % The inputs are:
    %
    %     data -- the radar image, nsamples x ntraces. Bandpass it first; the raw ADC pedestal
    %                   drifts and will pull the correlation
    %     window -- [lo,hi] samples bracketing the direct arrival. 0 uses the first 600 samples
    %     iterations -- how many times to rebuild the reference from the aligned traces
    %     max_lag -- the largest shift, in samples, that will be considered
    %     target -- the sample the direct arrival is moved to. 0 uses the rounded mean arrival,
    %                   which keeps the shifts as small as possible
    %     taper -- cosine taper, in samples, on each end of the correlation window
    %     reference -- an explicit reference wavelet, as a 1-D array. 0 builds one from the data
    %     min_corr -- traces whose correlation with the reference falls below this have no usable
    %                   direct arrival (at the ends of these lines the system was being moved, and
    %                   the correlation rails at max_lag on noise). Their arrival is interpolated
    %                   from the good traces either side rather than trusted
    %     smooth -- width, in traces, of a running median applied to the per-trace arrival before
    %                   it is used. The trigger is stable to ~0.3 samples within a profile but the
    %                   occasional trace misfires by tens of samples, and shifting those by what the
    %                   correlation asks would be worse than leaving them. An odd number; 0 is off
    %     return_shifted -- 1 to also return the aligned image
    %
    %%%%%%%%%%%%%%%
    % The outputs are:
    %
    %     out -- dict with 'index' (per-trace direct arrival, in samples, sub-sample precision),
    %            'shift' (what was applied to each trace to reach the datum), 'target' (the common
    %            sample), 'corr' (per-trace peak correlation, 0-1, as a quality flag), 'reference'
    %            (the final aligned reference wavelet) and 'data' (the aligned image)
    %
    %%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%
    """

    data = np.asarray(data,dtype=float)
    ns,ntr = data.shape

    if isinstance(window,(list,tuple,np.ndarray)):
        lo,hi = int(window[0]),int(min(window[1],ns))
    else:
        lo,hi = 0,min(600,ns)
    nw = hi-lo

    ############### The correlation window, demeaned and tapered so the ends do not ring
    w = data[lo:hi].copy()
    w = w-w.mean(axis=0,keepdims=True)
    if taper > 0 and 2*taper < nw:
        ramp = np.sin(np.linspace(0,np.pi/2,taper))**2
        w[:taper] *= ramp[:,None]
        w[-taper:] *= ramp[::-1,None]

    ############### Zero pad so the correlation is linear rather than circular over the window
    nfft = int(2**np.ceil(np.log2(2*nw)))
    freq = 2*np.pi*np.fft.rfftfreq(nfft)

    if isinstance(reference,(list,tuple,np.ndarray)):
        ref = np.asarray(reference,dtype=float)
    else:
        ref = w.mean(axis=1)

    shift = np.zeros(ntr)
    aligned = w
    for it in range(max(int(iterations),1)):
        F = np.fft.rfft(aligned,nfft,axis=0)
        R = np.fft.rfft(ref,nfft)
        cc = np.fft.irfft(F*np.conj(R)[:,None],nfft,axis=0)
        cc = np.fft.fftshift(cc,axes=0)
        centre = nfft//2
        k0,k1 = centre-max_lag,centre+max_lag+1
        seg = cc[k0:k1]
        pk = np.argmax(seg,axis=0)

        ############### Parabolic refinement of the correlation peak, for sub-sample lags
        pk = np.clip(pk,1,seg.shape[0]-2)
        j = np.arange(ntr)
        y0,y1,y2 = seg[pk-1,j],seg[pk,j],seg[pk+1,j]
        denom = (y0-2*y1+y2)
        frac = np.where(np.abs(denom) > 1e-30,0.5*(y0-y2)/np.where(np.abs(denom)>1e-30,denom,1),0.0)
        frac = np.clip(frac,-1,1)
        lag = (pk+frac+k0-centre)

        ############### Apply the increment and rebuild the reference from the aligned traces
        shift = shift+lag
        W = np.fft.rfft(w,nfft,axis=0)
        W = W*np.exp(1j*freq[:,None]*shift[None,:])
        aligned = np.fft.irfft(W,nfft,axis=0)[:nw]
        ref = aligned.mean(axis=1)

    ############### Quality: normalised correlation of each aligned trace with the reference
    a = aligned-aligned.mean(axis=0,keepdims=True)
    r = ref-ref.mean()
    corr = (a*r[:,None]).sum(axis=0)/np.maximum(np.sqrt((a*a).sum(axis=0)*(r*r).sum()),1e-30)

    ############### The absolute datum, from the envelope peak of the aligned reference
    envelope = np.abs(_hilbert_env(ref))
    ref_peak = float(np.argmax(envelope))
    # each trace was ADVANCED by 'shift' to reach the reference, so it started that much later
    index = lo+ref_peak+shift

    out = {'index_raw':index.copy(),'shift':shift,'corr':corr,'reference':ref,'window':[lo,hi]}

    ############### Traces with no recognisable direct arrival get theirs from the neighbours
    bad = corr < min_corr
    out['rejected'] = bad
    if bad.any() and (~bad).sum() > 1:
        j = np.arange(ntr)
        index = index.copy()
        index[bad] = np.interp(j[bad],j[~bad],index[~bad])
    elif bad.all():
        index = np.full(ntr,float(np.median(index)))

    ############### A running median over the along-track arrival, which removes the misfires
    if smooth and smooth > 1:
        index = median_filter(index,size=int(smooth),mode='nearest')
    out['index'] = index

    if target == 0:
        target = float(np.round(np.mean(index)))
    out['target'] = target

    if return_shifted == 1:
        move = target-index                       # what each trace still needs, in samples
        nfull = int(2**np.ceil(np.log2(ns)))+0
        F = np.fft.rfft(data,nfull,axis=0)
        kk = 2*np.pi*np.fft.rfftfreq(nfull)
        F = F*np.exp(-1j*kk[:,None]*move[None,:])
        out['data'] = np.fft.irfft(F,nfull,axis=0)[:ns]
    out['move'] = target-index

    return out


def _hilbert_env(x):
    n = len(x)
    X = np.fft.fft(x)
    h = np.zeros(n)
    h[0] = 1
    if n % 2 == 0:
        h[n//2] = 1
        h[1:n//2] = 2
    else:
        h[1:(n+1)//2] = 2
    return np.fft.ifft(X*h)
