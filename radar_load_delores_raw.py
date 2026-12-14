import matplotlib.pyplot as plt
import numpy as np
import os

###########################################################
################## NDH Tools self imports
from .elevation_shift import elevation_shift
from .depth_shift import depth_shift
from .distance_vector import distance_vector
from .polarstereo_inv import polarstereo_inv
from .read_delores_par import read_delores_par
############################################################

def radar_load_delores_raw(fn,plot_flag=0,elevation1_or_depth2=0,trace_spacing=1,load_data=1,
                           sample_range=0,dt=0,fc=3e6,offset=20.0,trace_bytes=0):
    """
    % (C) Nick Holschuh - Amherst College -- 2026 (Nick.Holschuh@gmail.com)
    %
    %     Loads a RAW DELORES acquisition file (.DAT) into the same structure that radar_load and
    %     radar_load_delores produce, so the three can be handled by the same downstream code.
    %
    %     These are the unprocessed field files -- no stacking, no filtering, no static removal and
    %     no pretrigger crop. Each record holds a hardware pretrigger (the direct wave lands near
    %     sample 225-255, depending on the file) followed by the ice column; in the GHOST files the
    %     coherent signal dies out by roughly sample 2800 and the rest of the 10250-sample record is
    %     noise. The samples are raw ADC counts (14 bit, +/-8192) sitting on a DC pedestal of a few
    %     hundred counts, so the direct wave is clipped and the bed is only a few counts.
    %
    %     File layout (little-endian, reverse engineered from the GHOST 2023/24 files and checked
    %     against the ReflexW products made from them):
    %       every trace is a 156-byte ReflexW-style header followed by the samples as int16, and the
    %       trace length is constant within a file (20658 bytes = 156 + 10251 samples for GHOST,
    %       where the final sample of each trace is a zero pad). In the trace header:
    %         int32 trace number at byte 0 (1-based, increments by one -- used to find the stride)
    %         float64 elevation at byte 38, distance at 46 (zero in the raw files), x/y at 54/62
    %         two further copies of x/y at 70/78 and 86/94, and of elevation at 102
    %
    %     The sample interval, sample count and sample format are NOT in the .DAT. They are in the
    %     ReflexW .PAR file the acquisition writes beside it, which this reads automatically -- for
    %     GHOST that is 4 ns, 10251 samples and a 41 us record. Do not take the sample interval from
    %     the ReflexW .R of a processed product: those were resampled (their processing list says so)
    %     and read 12 ns. With no .PAR present the trace stride is derived from the trace-number
    %     counter, int16 is assumed, and dt must be supplied.
    %
    %     Coordinates are polar stereographic (EPSG:3031) as written by the acquisition software;
    %     Latitude/Longitude are back-projected from them.
    %
    %%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%
    % The inputs are:
    %
    %     fn -- the .DAT filename, or a list of them to be concatenated in order
    %     plot_flag -- 0 or 1, for whether or not you want a plot included
    %     elevation1_or_depth2 -- 1 for true elevation, 2 for depth in ice, 0 for an empty object.
    %                   Defaults to 0, because the raw record still carries its pretrigger
    %     trace_spacing -- keep every Nth trace
    %     load_data -- 0 to read only the trace-header geometry (fast; no 'Data')
    %     sample_range -- [start,stop] samples to keep at load time, which is how you avoid holding
    %                   the (mostly empty) tail of the record in memory. 0 keeps the whole record
    %     dt -- the sample interval in seconds. 0 takes it from the .PAR (the normal case)
    %     fc -- center frequency (Hz), which the file does not store
    %     offset -- the transmitter/receiver antenna separation in metres, used to put 'Surface' at
    %                   the zero-offset surface return rather than at the direct arrival
    %     trace_bytes -- the trace stride in bytes. 0 takes it from the .PAR, or derives it from the
    %                   trace-number counter when there is no .PAR
    %
    %%%%%%%%%%%%%%%
    % The outputs are:
    %
    %     radar_data -- CReSIS-style keys: 'Data' (nsamples x ntraces, raw ADC counts), 'Time' (s,
    %                   from the start of the record, so the pretrigger is at positive time),
    %                   'Surface' (s, the zero-offset surface return -- the direct arrival pulled
    %                   back by offset/c), 'Bottom' (NaN; the raw files carry no picks),
    %                   'Elevation', 'Latitude', 'Longitude', 'GPS_time' (NaN, not stored), plus
    %                   'x', 'y', 'distance', 'im_end', 'orig_ind', 'filename', 'fc', 'dt',
    %                   'offset', 'direct_ind' (the direct-arrival sample, per file)
    %     depth_data -- the depth or elevation product
    %
    %%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%
    """

    if isinstance(fn,list) == 0:
        fn = [fn]

    concat_list = ['Elevation','GPS_time','Latitude','Longitude','Surface','Bottom','x','y']
    c_air = 299792458.0

    ############## Here we loop through the profiles and concatenate them
    for fn_ind,fn_temp in enumerate(fn):
        fsize = os.path.getsize(fn_temp)

        ############## The .PAR beside the .DAT is the authority on geometry, format and dt. It also
        ############## sets the trace header length, which is 158 bytes for float32 and 156 for int16
        par = None
        for ext in ['.PAR','.par']:
            if os.path.exists(fn_temp[:-4]+ext):
                par = read_delores_par(fn_temp[:-4]+ext)
                break

        if par is not None:
            header_bytes = par['header_bytes']
            sample_type = par['dtype']
            if trace_bytes == 0:
                trace_bytes_file = par['trace_bytes']
            else:
                trace_bytes_file = trace_bytes
            dt_file = par['dt'] if dt == 0 else dt
        else:
            if dt == 0:
                raise ValueError(f'{os.path.basename(fn_temp)}: no .PAR beside it, so dt must be given')
            header_bytes = 156
            sample_type = '<i2'
            trace_bytes_file = trace_bytes
            dt_file = dt

        ############## The trace stride. The int32 at byte 0 of each trace counts traces from 1, so
        ############## the stride is the only p for which that counter reads 2 at p and 3 at 2p
        if trace_bytes_file == 0:
            probe = np.fromfile(fn_temp,dtype=np.uint8,count=min(fsize,1<<22))
            stride = 0
            for p in range(header_bytes+2,len(probe)//2,2):
                if np.frombuffer(probe[p:p+4].tobytes(),'<i4')[0] == 2 and \
                   np.frombuffer(probe[2*p:2*p+4].tobytes(),'<i4')[0] == 3:
                    stride = p
                    break
            if stride == 0:
                raise ValueError(f'{os.path.basename(fn_temp)}: could not find the trace stride -- pass trace_bytes')
        else:
            stride = trace_bytes_file

        if fsize % stride != 0:
            raise ValueError(f'{os.path.basename(fn_temp)}: {fsize} bytes is not a whole number of {stride}-byte traces')
        ntraces_file = fsize//stride
        itemsize = np.dtype(sample_type).itemsize
        if par is not None:
            # the .PAR counts the trailing pad as a sample; it holds no data, so it is dropped
            nsamples_file = par['nsamples']-1
        else:
            nsamples_file = (stride-header_bytes)//itemsize-1

        if isinstance(sample_range,(list,tuple,np.ndarray)):
            s0,s1 = int(sample_range[0]),int(min(sample_range[1],nsamples_file))
        else:
            s0,s1 = 0,nsamples_file
        nsamples = s1-s0

        traces = np.memmap(fn_temp,dtype=np.uint8,mode='r',shape=(ntraces_file,stride))[::trace_spacing]
        geom = np.ascontiguousarray(traces[:,38:110]).view('<f8')

        radar_temp = {}
        radar_temp['Elevation'] = geom[:,0].copy()
        radar_temp['x'] = geom[:,2].copy()
        radar_temp['y'] = geom[:,3].copy()
        ll = polarstereo_inv(radar_temp['x'],radar_temp['y'])
        radar_temp['Latitude'] = ll['lat']
        radar_temp['Longitude'] = ll['long']
        radar_temp['GPS_time'] = np.full(len(geom),np.nan)
        radar_temp['Bottom'] = np.full(len(geom),np.nan)

        ############## The direct arrival, which sets where the record actually starts. It is a
        ############## hardware pretrigger, so it is constant within a file -- measure it once on a
        ############## stack rather than per trace, where the bed-strength noise would move it
        nst = min(2400,nsamples_file)
        stack = np.ascontiguousarray(traces[::max(len(traces)//200,1),header_bytes:header_bytes+itemsize*nst]).view(sample_type).astype(float)
        stack = np.abs(stack.mean(axis=0)-np.median(stack))
        direct_ind = int(np.argmax(stack))
        # the direct wave travels the antenna offset through air, so the zero-offset surface return
        # sits that much earlier than the direct arrival
        radar_temp['Surface'] = np.full(len(geom),direct_ind*dt_file-offset/c_air)

        if load_data == 1:
            data = np.ascontiguousarray(traces[:,header_bytes+itemsize*s0:header_bytes+itemsize*s1]).view(sample_type)
            radar_temp['Data'] = data.T.astype(float)

        if fn_ind == 0:
            radar_data = radar_temp
            radar_data['Time'] = (np.arange(nsamples)+s0)*dt_file
            radar_data['im_end'] = [0,len(geom)]
            radar_data['orig_ind'] = np.arange(0,len(geom))*trace_spacing
            radar_data['filename'] = [os.path.basename(fn_temp)]
            radar_data['direct_ind'] = [direct_ind]
        else:
            if nsamples != len(radar_data['Time']) or not np.isclose(dt_file,radar_data['Time'][1]-radar_data['Time'][0]):
                raise ValueError(f'{os.path.basename(fn_temp)} has a different time axis than the first file')
            for key in concat_list:
                radar_data[key] = np.concatenate([radar_data[key],radar_temp[key]])
            if load_data == 1:
                radar_data['Data'] = np.concatenate([radar_data['Data'],radar_temp['Data']],axis=1)
            radar_data['im_end'].append(len(radar_data['x']))
            radar_data['orig_ind'] = np.concatenate([radar_data['orig_ind'],np.arange(0,len(geom))*trace_spacing])
            radar_data['filename'].append(os.path.basename(fn_temp))
            radar_data['direct_ind'].append(direct_ind)

    radar_data['distance'] = distance_vector(radar_data['x'],radar_data['y'])
    radar_data['fc'] = fc
    radar_data['dt'] = dt_file
    radar_data['offset'] = offset
    radar_data['par'] = par

    ############# Here we do the depth or elevation shift
    if load_data == 0 or elevation1_or_depth2 == 0:
        depth_data = 'No depth data requested'
    elif elevation1_or_depth2 == 1:
        depth_data = elevation_shift(radar_data['Data'],radar_data['Time'],radar_data['Surface'],radar_data['Elevation'],radar_data['Bottom'])
    elif elevation1_or_depth2 == 2:
        depth_data = depth_shift(radar_data['Data'],radar_data['Time'],radar_data['Surface'],radar_data['Elevation'],radar_data['Bottom'])
    else:
        depth_data = 'No depth data requested'

    ############# The data are signed counts, so plot them linearly with a symmetric color scale
    if plot_flag == 1 and load_data == 1:
        image = radar_data['Data']-np.median(radar_data['Data'])
        clim = np.percentile(np.abs(image[:,::10]),99)

        plt.figure(figsize=(15,7))
        imdata = plt.imshow(image,extent=[radar_data['distance'][0]/1000,radar_data['distance'][-1]/1000,
                                          radar_data['Time'][-1]*1e9,radar_data['Time'][0]*1e9],
                            aspect='auto',cmap='gray_r',vmin=-clim,vmax=clim)
        plt.colorbar(imdata)
        plt.xlabel('Distance (km)')
        plt.ylabel('Record time (ns)')

    return radar_data,depth_data
