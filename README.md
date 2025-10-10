# ESP32 WiFi LR mode decoding lab

## Roadmap

Folders:

- ESP_upload -> ESP side code
    - 4difFrames -> send different types of frames
    - beaconStepFrames -> increases length of beacon frame
    - gnuradio_demo -> demo code for sending packets of certain length
    - wifiRx -> frames sniffer
- docker -> environment for gnuradio 3.7, mentioned in the report Chapter 3
- filtered-original-frames -> pre-proccessed frames (see chapter 6.1.4)
- frame_dumps -> captured LR frames
- legacy -> early versions and unused code
- gr-lrdsss -> implementation wrapper for the gnuradio
- payload_decoder_results
    - beacon_frames -> decoding of beacon captured frames
    - header_analysis -> header analysis scripts from chapter 7
    - lr22-splits-results -> decoding of captured frames at sps rate 22Msps
    - lr25-splits-results -> decoding of captured frames at sps rate 25Msps
    - original-frames-results -> decoding of the first provided LR frames
    - probe_req_frames -> decoding of probe request captured frames

## Environment

The python environment required for running various scripts
is defined in the `requirements.txt` file.
Run `pip install -r requirements.txt`
