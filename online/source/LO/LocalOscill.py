#!/usr/bin/python3.9
import midas
import midas.frontend
import midas.event
import numpy as np
import os, re
import json
import ColdLibraryv3 as coldlib
from ColdLibraryv3 import modules
import time
from datetime import datetime

writebank = False

class MyLOEquipment(midas.frontend.EquipmentBase):
    """
    We define an "equipment" for each logically distinct task that this frontend
    performs. For example, you may have one equipment for reading data from a
    device and sending it to a midas buffer, and another equipment that updates
    summary statistics every 10s.
    
    Each equipment class you define should inherit from 
    `midas.frontend.EquipmentBase`, and should define a `readout_func` function.
    If you're creating a "polled" equipment (rather than a periodic one), you
    should also define a `poll_func` function in addition to `readout_func`.
    """
    def __init__(self, client):
        # The name of our equipment. This name will be used on the midas status
        # page, and our info will appear in /Equipment/MyPeriodicEquipment in
        # the ODB.
        self.equip_name = "LocalOscill"
        
        # Define the "common" settings of a frontend. These will appear in
        # /Equipment/MyPeriodicEquipment/Common. The values you set here are
        # only used the very first time this frontend/equipment runs; after 
        # that the ODB settings are used.
        default_common = midas.frontend.InitialEquipmentCommon()
        # attenzione molti modi python/midas/frontend.py sono non supportati
        default_common.equip_type = midas.EQ_PERIODIC
        default_common.buffer_name = "SYSTEM"
        default_common.trigger_mask = 0
        default_common.event_id = 7
        default_common.period_ms = 100
        default_common.read_when = midas.RO_ALWAYS
        default_common.log_history = 0

        # You MUST call midas.frontend.EquipmentBase.__init__ in your equipment's __init__ method!
        midas.frontend.EquipmentBase.__init__(self, client, self.equip_name, default_common)
        
        #### apro comunicazione strumenti
        self.RShandler = coldlib.RS(modules["RS_SMA100B"])
        self.Teledyne = coldlib.Teledyne(modules["T3AFG500"])
        self.KSpump = coldlib.KS(modules["Keysight_EXG"])

        #### leggo i parametri dagli strumenti
        powerRS = float(self.RShandler.power())
        freqRS = float(self.RShandler.freq())
        onoffRS = int(self.RShandler.output())
        roscRS = str(self.RShandler.phase_ref())
        parTeledCh1 = self.Teledyne.inst.query('C1:BSWV?')
        parTeledCh2 = self.Teledyne.inst.query('C2:BSWV?')
        stateTeledCh1 = self.Teledyne.inst.query('C1:OUTP?')
        stateTeledCh2 = self.Teledyne.inst.query('C2:OUTP?')
        roscTeled = self.Teledyne.inst.query('ROSC?')
        
        powerKS = float(self.KSpump.power())
        freqKS = float(self.KSpump.freq())
        onoffKS = int(self.KSpump.output())
        roscKS = str(self.KSpump.phase_ref())

        #variabile si/no se è stato cambiato qualche parametro. False = NO, True = YES
        hasChanged : bool = False


        #### uso regex per estrarre da tutta la stringa dei parametri del teledyne la frequenza e l'ampiezza
        match1 = re.search(r'FRQ,(.*?)HZ',parTeledCh1)
        freqTeledCh1 = float(match1.group(1))
        match1 = re.search(r'AMP,(.*?)V,AMPVRMS',parTeledCh1)
        ampTeledCh1 = float(match1.group(1))

        match2 = re.search(r'FRQ,(.*?)HZ',parTeledCh2)
        freqTeledCh2 = float(match2.group(1))
        match2 = re.search(r'AMP,(.*?)V,AMPVRMS',parTeledCh2)
        ampTeledCh2 = float(match2.group(1))

        match1 = re.search(r'OUTP (.*?),LOAD',stateTeledCh1)
        strTeledCh1 = match1.group(1)
        match2 = re.search(r'OUTP (.*?),LOAD',stateTeledCh2)
        strTeledCh2 = match2.group(1)

        match = re.search(r'ROSC (.*?),',roscTeled)
        roscTeled = match.group(1)


        if strTeledCh1 == 'OFF':
            onoffTeledCh1 : int = 0
        elif strTeledCh1 == 'ON':
            onoffTeledCh1 : int = 1
        else:
            print('break') #mettere messaggio errore midas

        if strTeledCh2 == 'OFF':
            onoffTeledCh2 : int = 0
        elif strTeledCh2 == 'ON':
            onoffTeledCh2 : int = 1
        else:
            print('break') #mettere messaggio errore midas
        
        client.odb_set("/Equipment/{:}/Variables/{:}".format(self.equip_name, "freq RS"), freqRS)
        client.odb_set("/Equipment/{:}/Variables/{:}".format(self.equip_name, "power RS"), powerRS)
        client.odb_set("/Equipment/{:}/Variables/{:}".format(self.equip_name, "Ref Oscill RS"), roscRS)
        client.odb_set("/Equipment/{:}/Variables/{:}".format(self.equip_name, "onoff RS"), onoffRS)
        client.odb_set("/Equipment/{:}/Variables/{:}".format(self.equip_name, "freq Teled Ch1"), freqTeledCh1)
        client.odb_set("/Equipment/{:}/Variables/{:}".format(self.equip_name, "Vpp Teled Ch1"), ampTeledCh1)
        client.odb_set("/Equipment/{:}/Variables/{:}".format(self.equip_name, "onoff Teled Ch1"), onoffTeledCh1)
        client.odb_set("/Equipment/{:}/Variables/{:}".format(self.equip_name, "freq Teled Ch2"), freqTeledCh2)
        client.odb_set("/Equipment/{:}/Variables/{:}".format(self.equip_name, "Vpp Teled Ch2"), ampTeledCh2)
        client.odb_set("/Equipment/{:}/Variables/{:}".format(self.equip_name, "onoff Teled Ch2"), onoffTeledCh2)
        client.odb_set("/Equipment/{:}/Variables/{:}".format(self.equip_name, "Ref Oscill Teled"), roscTeled)
        client.odb_set("/Equipment/{:}/Variables/{:}".format(self.equip_name, "freq Pump"), freqKS)
        client.odb_set("/Equipment/{:}/Variables/{:}".format(self.equip_name, "power Pump"), powerKS)
        client.odb_set("/Equipment/{:}/Variables/{:}".format(self.equip_name, "Ref Oscill Pump"), roscKS)
        client.odb_set("/Equipment/{:}/Variables/{:}".format(self.equip_name, "onoff Pump"), onoffKS)

        client.odb_set("/Equipment/{:}/Variables/{:}".format(self.equip_name, "hasChanged"), hasChanged)
        client.odb_set("/Equipment/{:}/daqCalibration/{:}".format(self.equip_name, "Calib"), False)
        
        # You can set the status of the equipment (appears in the midas status page)
        self.set_status("LO Initialized")
        
        
    #def poll_func(self):
     #   return False
        
        
    def readout_func(self):

        hasChanged = self.client.odb_get("/Equipment/{:}/Variables/{:}".format(self.equip_name, "hasChanged"))
        Calib = self.client.odb_get("/Equipment/{:}/daqCalibration/{:}".format(self.equip_name, "Calib"))
        twpaCalib = self.client.odb_get("/Equipment/{:}/twpaCalib/{:}".format(self.equip_name, "twpaCalib"))

        if hasChanged == True:
        
            freqRS = self.client.odb_get("/Equipment/{:}/Variables/{:}".format(self.equip_name, "freq RS"))
            powerRS = self.client.odb_get("/Equipment/{:}/Variables/{:}".format(self.equip_name, "power RS"))
            roscRS = self.client.odb_get("/Equipment/{:}/Variables/{:}".format(self.equip_name, "Ref Oscill RS"))
            onoffRS = self.client.odb_get("/Equipment/{:}/Variables/{:}".format(self.equip_name, "onoff RS"))
            freqTeledCh1 = self.client.odb_get("/Equipment/{:}/Variables/{:}".format(self.equip_name, "freq Teled Ch1"))
            ampTeledCh1 = self.client.odb_get("/Equipment/{:}/Variables/{:}".format(self.equip_name, "Vpp Teled Ch1"))
            onoffTeledCh1 = self.client.odb_get("/Equipment/{:}/Variables/{:}".format(self.equip_name, "onoff Teled Ch1"))
            freqTeledCh2 = self.client.odb_get("/Equipment/{:}/Variables/{:}".format(self.equip_name, "freq Teled Ch2"))
            ampTeledCh2 = self.client.odb_get("/Equipment/{:}/Variables/{:}".format(self.equip_name, "Vpp Teled Ch2"))
            onoffTeledCh2 = self.client.odb_get("/Equipment/{:}/Variables/{:}".format(self.equip_name, "onoff Teled Ch2"))
            roscTeled = self.client.odb_get("/Equipment/{:}/Variables/{:}".format(self.equip_name, "Ref Oscill Teled"))
            freqKS = self.client.odb_get("/Equipment/{:}/Variables/{:}".format(self.equip_name, "freq Pump"))
            powerKS = self.client.odb_get("/Equipment/{:}/Variables/{:}".format(self.equip_name, "power Pump"))
            roscKS = self.client.odb_get("/Equipment/{:}/Variables/{:}".format(self.equip_name, "Ref Oscill Pump"))
            onoffKS = self.client.odb_get("/Equipment/{:}/Variables/{:}".format(self.equip_name, "onoff Pump"))
            
            if onoffTeledCh1 == 1:
                strTeledCh1 : str = 'ON'
            elif onoffTeledCh1 == 0:
                strTeledCh1 : str = 'OFF'
            else:
                print('break') #mettere messaggio errore midas

            if onoffTeledCh2 == 1:
                strTeledCh2 : str = 'ON'
            elif onoffTeledCh2 == 0:
                strTeledCh2 : str = 'OFF'
            else:
                print('break') #mettere messaggio errore midas
            #### set dei parametri sugli strumenti
            self.RShandler.power(powerRS)
            self.RShandler.freq(freqRS)
            self.RShandler.phase_ref(roscRS)
            self.RShandler.output(onoffRS)
            self.Teledyne.amp(1,ampTeledCh1)
            self.Teledyne.freq(1,freqTeledCh1)
            self.Teledyne.output(1,strTeledCh1)
            self.Teledyne.amp(2,ampTeledCh2)
            self.Teledyne.freq(2,freqTeledCh2)
            self.Teledyne.output(2,strTeledCh2)
            self.Teledyne.ref(roscTeled)
            self.KSpump.power(powerKS)
            self.KSpump.freq(freqKS)
            self.KSpump.phase_ref(roscKS)
            self.KSpump.output(onoffKS)

            self.Teledyne.ref_out('ON')
            hasChanged = False
            self.client.odb_set("/Equipment/{:}/Variables/{:}".format(self.equip_name, "hasChanged"), hasChanged)

            

        #prepares twpa working point calibration
        if twpaCalib == True:
            
            newfile = self.client.odb_get("/Equipment/{:}/twpaCalib/{:}".format(self.equip_name, "New_file"))
            freqKS = self.client.odb_get("/Equipment/{:}/Variables/{:}".format(self.equip_name, "freq Pump"))
            powerKS = self.client.odb_get("/Equipment/{:}/Variables/{:}".format(self.equip_name, "power Pump"))
            self.KSpump.power(powerKS)
            self.KSpump.freq(freqKS)
            
            if newfile:
                f_start = self.client.odb_get("/Equipment/{:}/twpaCalib/{:}".format(self.equip_name, "fstart"))
                f_stop = self.client.odb_get("/Equipment/{:}/twpaCalib/{:}".format(self.equip_name, "fstop"))
                N_freqs = self.client.odb_get("/Equipment/{:}/twpaCalib/{:}".format(self.equip_name, "nfreqs"))

                p_start = self.client.odb_get("/Equipment/{:}/twpaCalib/{:}".format(self.equip_name, "pstart"))
                p_stop = self.client.odb_get("/Equipment/{:}/twpaCalib/{:}".format(self.equip_name, "pstop"))
                N_pow = self.client.odb_get("/Equipment/{:}/twpaCalib/{:}".format(self.equip_name, "npow"))

                data = np.c_[f_start, f_stop, N_freqs, p_start, p_stop, N_pow]
                now = datetime.now()
                timestamp = now.strftime("%Y-%m-%d_%H-%M-%S")
                filepathname = '/home/cold/data/calib/twpaPumpMap_{:}_{:}.txt'.format(self.equip_name, timestamp)
                np.savetxt(filepathname, data)

                self.client.odb_set("/Equipment/{:}/twpaCalib/{:}".format(self.equip_name, "File_path_name"), filepathname)

                newfile = False
                self.client.odb_set("/Equipment/{:}/twpaCalib/{:}".format(self.equip_name, "New_file"), newfile)

            twpaCalib = False
            self.client.odb_set("/Equipment/{:}/twpaCalib/{:}".format(self.equip_name, "twpaCalib"), twpaCalib)
            
            

        # #starts daq electronics calibration
        # if Calib == True:
        #     f_start = self.client.odb_get("/Equipment/{:}/daqCalibration/{:}".format(self.equip_name, "f_start"))
        #     f_stop = self.client.odb_get("/Equipment/{:}/daqCalibration/{:}".format(self.equip_name, "f_stop"))
        #     N = self.client.odb_get("/Equipment/{:}/daqCalibration/{:}".format(self.equip_name, "N_steps"))
        #     freqs = np.linspace(f_start, f_stop, N+1)
        #     self.client.odb_set("/Equipment/{:}/daqCalibration/{:}".format(self.equip_name, "freqs"), freqs)

        #     val = self.client.odb_get("/Equipment/{:}/Variables/{:}".format(self.equip_name, "freq Pump"))
        #     self.KSpump.freq(val)
        #     #self.client.odb_set("/Equipment/{:}/daqCalibration/{:}".format(self.equip_name, "Calib"), False)

        #starts daq electronics calibration
        if Calib == True:

            val = self.client.odb_get("/Equipment/{:}/Variables/{:}".format(self.equip_name, "freq Pump"))
            self.KSpump.freq(val)
            self.client.odb_set("/Equipment/{:}/daqCalibration/{:}".format(self.equip_name, "Calib"), False)

        
        global writebank

        #writes bank with all the LO parameters only once at beginning of run
        if writebank:
            freqRS = self.client.odb_get("/Equipment/{:}/Variables/{:}".format(self.equip_name, "freq RS"))
            powerRS = self.client.odb_get("/Equipment/{:}/Variables/{:}".format(self.equip_name, "power RS"))
            freqTeledCh1 = self.client.odb_get("/Equipment/{:}/Variables/{:}".format(self.equip_name, "freq Teled Ch1"))
            ampTeledCh1 = self.client.odb_get("/Equipment/{:}/Variables/{:}".format(self.equip_name, "Vpp Teled Ch1"))
            freqTeledCh2 = self.client.odb_get("/Equipment/{:}/Variables/{:}".format(self.equip_name, "freq Teled Ch2"))
            ampTeledCh2 = self.client.odb_get("/Equipment/{:}/Variables/{:}".format(self.equip_name, "Vpp Teled Ch2"))
            freqKS = self.client.odb_get("/Equipment/{:}/Variables/{:}".format(self.equip_name, "freq Pump"))
            powerKS = self.client.odb_get("/Equipment/{:}/Variables/{:}".format(self.equip_name, "power Pump"))

            event = midas.event.Event()

            datum = [freqRS,powerRS,freqTeledCh1,ampTeledCh1,freqTeledCh2,ampTeledCh2,freqKS,powerKS]
            event.create_bank("LOSC",midas.TID_DOUBLE,datum)


            writebank=False
            self.set_status("Running")   
            return event

        self.set_status("Running")   
        
        return None
        



class MyFrontend(midas.frontend.FrontendBase):
    """
    A frontend contains a collection of equipment.
    You can access self.client to access the ODB etc (see `midas.client.MidasClient`).
    """
    def __init__(self):
        # You must call __init__ from the base class.
        midas.frontend.FrontendBase.__init__(self, "LocalOscill")
        
        # You can add equipment at any time before you call `run()`, but doing
        # it in __init__() seems logical.
        self.add_equipment(MyLOEquipment(self.client))
        

        
    def begin_of_run(self, run_number):
        """
        This function will be called at the beginning of the run.
        You don't have to define it, but you probably should.
        You can access individual equipment classes through the `self.equipment`
        dict if needed.
        """
        self.set_all_equipment_status("Running", "greenLight")
        self.client.msg("Frontend has seen start of run number %d" % run_number)

        with_LO = self.client.odb_get("/Experiment/Run Parameters/{:}".format("With_LO"))
        with_TWPA = self.client.odb_get("/Experiment/Run Parameters/{:}".format("With_TWPA"))

        if with_LO:
            #calcola le frequenze dei LO dalle frequenze dei modi della cavita
            fmode1 = self.client.odb_get("/Equipment/VNA/vnaCalib/{:}".format("freq_mode1"))
            fmode2 = self.client.odb_get("/Equipment/VNA/vnaCalib/{:}".format("freq_mode2"))
            fmode3 = self.client.odb_get("/Equipment/VNA/vnaCalib/{:}".format("freq_mode3"))

            freqRS = float(round(fmode1 - 1.25e6))
            freqTeledCh1 = float(round(fmode2 - freqRS - 1.25e6))
            freqTeledCh2 = float(round(fmode3 - freqRS - 1.25e6))

            #setta le frequenze sugli strumenti e le scrive in ODB
            self.equipment['LocalOscill'].RShandler.freq(freqRS)
            self.client.odb_set("/Equipment/{:}/Variables/{:}".format(self.equipment['LocalOscill'].equip_name, "freq RS"), freqRS)
            self.equipment['LocalOscill'].Teledyne.freq(1,freqTeledCh1)
            self.client.odb_set("/Equipment/{:}/Variables/{:}".format(self.equipment['LocalOscill'].equip_name, "freq Teled Ch1"), freqTeledCh1)
            self.equipment['LocalOscill'].Teledyne.freq(2,freqTeledCh2)
            self.client.odb_set("/Equipment/{:}/Variables/{:}".format(self.equipment['LocalOscill'].equip_name, "freq Teled Ch2"), freqTeledCh2)

            self.client.msg("LO frequencies from cavity modes: RS {:.0f} Hz, Teled Ch1 {:.0f} Hz, Teled Ch2 {:.0f} Hz".format(freqRS, freqTeledCh1, freqTeledCh2))

            self.equipment['LocalOscill'].RShandler.output(1)
            self.client.odb_set("/Equipment/{:}/Variables/{:}".format(self.equipment['LocalOscill'].equip_name, "onoff RS"), 1)
            self.equipment['LocalOscill'].Teledyne.output(1,'ON')
            self.client.odb_set("/Equipment/{:}/Variables/{:}".format(self.equipment['LocalOscill'].equip_name, "onoff Teled Ch1"), 1)
            self.equipment['LocalOscill'].Teledyne.output(2,'ON')
            self.client.odb_set("/Equipment/{:}/Variables/{:}".format(self.equipment['LocalOscill'].equip_name, "onoff Teled Ch2"), 1)

        if with_TWPA:
            self.equipment['LocalOscill'].KSpump.output(1)
            self.client.odb_set("/Equipment/{:}/Variables/{:}".format(self.equipment['LocalOscill'].equip_name, "onoff Pump"), 1)

        global writebank
        writebank  = True

        return midas.status_codes["SUCCESS"]
        
    def end_of_run(self, run_number):
        self.set_all_equipment_status("Finished", "greenLight")
        self.client.msg("Frontend has seen end of run number %d" % run_number)

        with_LO = self.client.odb_get("/Experiment/Run Parameters/{:}".format("With_LO"))
        #with_TWPA = self.client.odb_get("/Experiment/Run Parameters/{:}".format("With_TWPA"))

        if with_LO:
            self.equipment['LocalOscill'].RShandler.output(0)
            self.client.odb_set("/Equipment/{:}/Variables/{:}".format(self.equipment['LocalOscill'].equip_name, "onoff RS"), 0)
            self.equipment['LocalOscill'].Teledyne.output(1,'OFF')
            self.client.odb_set("/Equipment/{:}/Variables/{:}".format(self.equipment['LocalOscill'].equip_name, "onoff Teled Ch1"), 0)
            self.equipment['LocalOscill'].Teledyne.output(2,'OFF')
            self.client.odb_set("/Equipment/{:}/Variables/{:}".format(self.equipment['LocalOscill'].equip_name, "onoff Teled Ch2"), 0)

        #la pompa del TWPA resta accesa a fine run
        # if with_TWPA:
        #     self.equipment['LocalOscill'].KSpump.output(0)
        #     self.client.odb_set("/Equipment/{:}/Variables/{:}".format(self.equipment['LocalOscill'].equip_name, "onoff Pump"), 0)

        return midas.status_codes["SUCCESS"]
    
    def frontend_exit(self):
        """
        Most people won't need to define this function, but you can use
        it for final cleanup if needed.
        """
        self.equipment['LocalOscill'].RShandler.close()
        self.equipment['LocalOscill'].Teledyne.close()
        self.equipment['LocalOscill'].KSpump.close()
        self.equipment['LocalOscill'].set_status("Stopped")
        print("Goodbye from user code!")
        
if __name__ == "__main__":
    # The main executable is very simple - just create the frontend object,
    # and call run() on it.
    with MyFrontend() as my_fe:
        my_fe.run()

