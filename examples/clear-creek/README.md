# Clear Creek, Iowa

The [local launcher](run.sh) requires a prepared case directory, the local
NOAA forcing engine and the existing NGIAB image. Case data stay outside Git.

The Model 252 run spans 168 hourly intervals from 12 July 2021
at 00:00 UTC to 19 July at 00:00 UTC. It includes the 15 July peaks at
Oxford and Coralville. The case uses 34 hydrofabric divides and 1,653
Hydrography90m hillslope–link pairs.

HLM and t-route restart from the same hour of the continuous simulation.
The [comparison](check.py) checks rainfall, PET, divide exports and routed
discharge against that simulation.
