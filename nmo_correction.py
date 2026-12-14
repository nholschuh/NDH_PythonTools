import numpy as np

def nmo_correction(data,time,offset,velocity=1.68e8,fill=np.nan):
    """
    % (C) Nick Holschuh - Amherst College -- 2026 (Nick.Holschuh@gmail.com)
    %
    %     Normal-moveout correction for a constant-offset profile. The recorded two-way time to a
    %     reflector at depth z over an antenna separation "offset" is
    %
    %         t = 2*sqrt(z**2+(offset/2)**2)/velocity   so   t_nmo**2 = t**2-(offset/velocity)**2
    %
    %     and this resamples each trace from t onto t_nmo, which is the zero-offset time. The
    %     correction is a stretch towards earlier times that is large only where t is comparable to
    %     offset/velocity: with a 20 m separation in ice it is 7 ns (half a sample at 12 ns) at
    %     1 us, and 0.3 ns at a 27 us bed.
    %
    %     Samples at negative time (the hardware pretrigger, if the record has not been cropped yet)
    %     have no moveout to undo and are passed through untouched, so that the trace carries no step
    %     for a later filter to ring on. Samples whose source time falls off the end of the record
    %     come back as "fill".
    %
    %%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%
    % The inputs are:
    %
    %     data -- the radar image, nsamples x ntraces
    %     time -- the time axis in seconds, measured from the transmit instant (NOT from the start
    %                   of the record -- subtract the surface/direct arrival first)
    %     offset -- the transmitter/receiver separation in metres
    %     velocity -- the radar wave speed in m/s (1.68e8 for ice)
    %     fill -- the value given to samples with no zero-offset equivalent
    %
    %%%%%%%%%%%%%%%
    % The outputs are:
    %
    %     nmo_data -- the corrected image, on the same time axis as the input
    %
    %%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%
    """

    time = np.asarray(time,dtype=float)
    data = np.asarray(data,dtype=float)

    ############### For each output (zero-offset) time, the recorded time it came from
    t_src = np.sqrt(time**2+(offset/velocity)**2)
    pretrigger = time < 0
    t_src[pretrigger] = time[pretrigger]         # the pretrigger has no moveout to undo

    ############### Linear interpolation of every trace onto that axis, done as one gather
    ind = np.interp(t_src,time,np.arange(len(time)),left=np.nan,right=np.nan)
    good = np.isfinite(ind)
    i0 = np.zeros(len(time),dtype=int)
    i0[good] = np.floor(ind[good]).astype(int)
    i0 = np.clip(i0,0,len(time)-2)
    frac = np.zeros(len(time))
    frac[good] = ind[good]-i0[good]

    nmo_data = np.full(data.shape,float(fill) if fill is not None else np.nan)
    w = frac[:,None]
    nmo_data[good] = (data[i0][good]*(1-w[good])+data[i0+1][good]*w[good])

    return nmo_data
