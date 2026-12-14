import numpy as np
import os
import re

def read_delores_par(fn,verbose=0):
    """
    % (C) Nick Holschuh - Amherst College -- 2026 (Nick.Holschuh@gmail.com)
    %
    %     Reads a ReflexW .PAR parameter file, which is what the DELORES acquisition writes beside
    %     each raw .DAT. It is the authority on the things the .DAT itself does not carry: the
    %     sample interval, the sample count, the trace count and the sample format.
    %
    %     Field offsets (little-endian), the same ones the .R headers of ReflexW products use:
    %       0x1A4  int32   number of samples per trace
    %       0x1A8  int32   number of traces
    %       0x1C4  int32   sample format, 2 = int16 and 3 = float32
    %       0x1F4  float64 sample interval in ns
    %       0x1FC  float64 record length in ns (nsamples*dt, so a useful consistency check)
    %
    %     The format also fixes the trace header length -- 156 bytes for int16 and 158 for float32 --
    %     so trace_bytes here reproduces the .DAT file size exactly for every GHOST file.
    %
    %%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%
    % The inputs are:
    %
    %     fn -- the .PAR filename, or the .DAT whose .PAR sits beside it
    %     verbose -- 1 to print the header as a readable block
    %
    %%%%%%%%%%%%%%%
    % The outputs are:
    %
    %     par -- dict with 'nsamples', 'ntraces', 'format', 'dtype', 'header_bytes', 'trace_bytes',
    %            'dt' (s), 'dt_ns', 'record_ns', 'strings' (the text fields, e.g. 'const.offset'
    %            and the axis labels) and 'processing' (the ReflexW processing list it carries)
    %
    %%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%
    """

    if fn.lower().endswith('.dat'):
        for ext in ['.PAR','.par']:
            if os.path.exists(fn[:-4]+ext):
                fn = fn[:-4]+ext
                break

    b = np.fromfile(fn,dtype=np.uint8).tobytes()

    par = {}
    par['nsamples'],par['ntraces'] = [int(x) for x in np.frombuffer(b[0x1A4:0x1AC],'<i4')]
    par['format'] = int(np.frombuffer(b[0x1C4:0x1C8],'<i4')[0])
    par['dt_ns'] = float(np.frombuffer(b[0x1F4:0x1FC],'<f8')[0])
    par['dt'] = par['dt_ns']*1e-9
    par['record_ns'] = float(np.frombuffer(b[0x1FC:0x204],'<f8')[0])

    # the sample format sets both the dtype and the trace header length
    par['dtype'] = {2:'<i2',3:'<f4'}[par['format']]
    par['header_bytes'] = {2:156,3:158}[par['format']]
    par['trace_bytes'] = par['header_bytes']+par['nsamples']*np.dtype(par['dtype']).itemsize

    ############### The text fields, in file order. ReflexW writes them as loose null-padded strings
    known = ['const.offset','Pointmode','LINIE','manual input','METER','ns',
             'DISTANCE [METER]','TIME [ns]','AMPLITUDE']
    steps = ['move starttime','make equidist.traces','resampling','bandpassfrequency',
             'background removal','div. compensation','time cut','static correction','migration']
    found = [m.group().decode('latin1').strip() for m in re.finditer(rb'[ -~]{4,}',b)]
    par['strings'] = [s for s in found if s in known]
    par['processing'] = [s for s in found if s in steps]
    par['other_strings'] = [s for s in found if s not in known and s not in steps]
    par['filename'] = os.path.basename(fn)

    if verbose == 1:
        print('%s' % par['filename'])
        print('  %d samples x %d traces, format %d (%s), %d-byte trace header' % (
            par['nsamples'],par['ntraces'],par['format'],
            {2:'int16',3:'float32'}[par['format']],par['header_bytes']))
        print('  dt %.3f ns, record %.0f ns (%.2f us), trace %d bytes' % (
            par['dt_ns'],par['record_ns'],par['record_ns']/1000,par['trace_bytes']))
        if par['strings']:
            print('  fields: '+', '.join(par['strings']))
        if par['processing']:
            print('  processing list: '+', '.join(par['processing']))

    return par
