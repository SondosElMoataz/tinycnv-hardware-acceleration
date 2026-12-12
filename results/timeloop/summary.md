# TinyCNV Timeloop results

Energy is in relative ERT units (1 = one 16-bit RF read), not pJ. Accesses are scalar words.

## Performance and energy

| Layer | Dataflow | MACs | Cycles | Util. | Energy/MAC | MAC | RF | AccBuf | GLB | MainMem | Network |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| conv1 | ws | 442,368 | 18,432 | 0.38 | 3.878 | 0.330 | 0.032 | 0.867 | 0.117 | 2.293 | 0.238 |
| conv1 | os | 442,368 | 6,912 | 1.00 | 3.363 | 0.330 | 0.449 | 0.051 | 0.108 | 2.293 | 0.132 |
| conv2 | ws | 1,179,648 | 18,432 | 1.00 | 1.777 | 0.330 | 0.033 | 0.335 | 0.117 | 0.762 | 0.200 |
| conv2 | os | 1,179,648 | 18,432 | 1.00 | 1.770 | 0.330 | 0.421 | 0.010 | 0.153 | 0.762 | 0.094 |
| conv2 | free | 1,179,648 | 24,576 | 0.75 | 1.659 | 0.330 | 0.079 | 0.220 | 0.171 | 0.762 | 0.096 |
| conv3 | ws | 1,179,648 | 18,432 | 1.00 | 2.233 | 0.330 | 0.033 | 0.340 | 0.121 | 1.090 | 0.319 |
| conv3 | os | 1,179,648 | 18,432 | 1.00 | 2.124 | 0.330 | 0.421 | 0.005 | 0.157 | 1.090 | 0.120 |
| conv3 | free | 1,179,648 | 29,184 | 0.63 | 1.968 | 0.330 | 0.085 | 0.110 | 0.241 | 1.090 | 0.112 |
| fc1 | ws | 65,536 | 4,352 | 0.24 | 54.018 | 0.330 | 0.101 | 0.343 | 1.201 | 50.830 | 1.213 |
| fc1 | os | 65,536 | 8,192 | 0.12 | 53.509 | 0.330 | 0.422 | 0.001 | 1.237 | 50.830 | 0.689 |
| fc2 | ws | 640 | 45 | 0.22 | 59.961 | 0.330 | 0.108 | 0.327 | 1.285 | 56.250 | 1.660 |
| fc2 | os | 640 | 128 | 0.08 | 59.095 | 0.330 | 0.465 | 0.034 | 1.285 | 56.250 | 0.731 |

## Memory accesses (scalar words, all instances)

| Layer | Dataflow | MainMemory | GLB | AccBuf | PsumRF | WeightRF | InputRF | Array word-hops W/I/O |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| conv1 | ws | 20,284 | 89,404 | 278,528 | 0 | 456,192 | 0 | 83k/560k/115k |
| conv1 | os | 20,284 | 82,492 | 16,384 | 868,352 | 497,664 | 0 | 20k/218k/90k |
| conv2 | ws | 17,984 | 239,168 | 286,720 | 0 | 1,253,376 | 0 | 406k/1413k/173k |
| conv2 | os | 17,984 | 312,896 | 8,192 | 2,351,104 | 0 | 0 | 848k/173k/45k |
| conv2 | free | 17,984 | 349,760 | 188,416 | 0 | 1,253,376 | 1,769,472 | 270k/327k/144k |
| conv3 | ws | 25,728 | 246,912 | 290,816 | 0 | 1,253,376 | 0 | 406k/1413k/516k |
| conv3 | os | 25,728 | 320,640 | 4,096 | 2,355,200 | 0 | 0 | 425k/1032k/23k |
| conv3 | free | 25,728 | 492,672 | 94,208 | 0 | 1,253,376 | 1,966,080 | 381k/90k/217k |
| fc1 | ws | 66,624 | 136,256 | 16,320 | 0 | 131,072 | 81,920 | 360k/53k/102k |
| fc1 | os | 66,624 | 140,352 | 64 | 131,008 | 0 | 0 | 459k/36k/0k |
| fc2 | ws | 714 | 1,418 | 150 | 0 | 1,280 | 960 | 3k/1k/2k |
| fc2 | os | 714 | 1,418 | 10 | 1,270 | 0 | 960 | 4k/1k/0k |

## Tiling (outer to inner; spatial factors in brackets)

| Layer | Dataflow | MainMemory | GLB | AccBuf | PsumRF | WeightRF | InputRF |
| --- | --- | --- | --- | --- | --- | --- | --- |
| conv1 | ws | P4 | P2 | P2 M2 Q2 R3 S3 [C3Y M8X] |  | Q16 P2 |  |
| conv1 | os | P2 | M2 Q2 | Q2 P2 [M8Y Q8X] | S3 | P8 C3 | R3 |
| conv2 | ws |  | P2 M2 | Q8 C2 M2 S3 R3 [C8Y M8X] |  | P8 Q2 |  |
| conv2 | os | P2 | Q2 P2 | M2 [M8Y P2X Q4X] | C2 P2 Q2 | R3 C8 M2 | S3 |
| conv2 | free | Q2 | P2 Q2 M2 | S3 [M2Y R3Y C4X Q2X] | M4 P4 | C2 P2 | Q2 M2 C2 |
| conv3 | ws |  | M2 | C4 Q4 S3 M4 R3 [C8Y M8X] |  | P8 Q2 |  |
| conv3 | os | M4 | M2 P2 | Q2 [M8Y P4X Q2X] | C8 | C2 | Q2 S3 R3 C2 |
| conv3 | free | Q2 | Q2 | C2 M8 [C8Y R3X M2X] | M4 | P2 S3 | Q2 P4 C2 |
| fc1 | ws | M4 |  | C128 M4 [C8Y M4X] |  |  |  |
| fc1 | os | M4 |  |  [M8Y] | C4 M2 | C4 | C64 |
| fc2 | ws |  |  | C8 M2 [C8Y M5X] |  |  |  |
| fc2 | os |  |  |  [M5Y] | C2 | C16 | M2 C2 |

## Coefficient sensitivity: WS energy / OS energy

Each energy class is scaled by 0.25x or 4x while the others stay fixed, with mappings fixed.
Values below 1 favour WS.

| Layer | Baseline | MAC x0.25 / x4 | RF x0.25 / x4 | AccBuf x0.25 / x4 | GLB x0.25 / x4 | MainMemory x0.25 / x4 | Network x0.25 / x4 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| conv1 | 1.15 | 1.17 / 1.12 | 1.27 / 0.84 | 0.97 / 1.84 | 1.15 / 1.15 | 1.31 / 1.05 | 1.13 / 1.22 |
| conv2 | 1.00 | 1.00 / 1.00 | 1.20 / 0.62 | 0.87 / 1.55 | 1.02 / 0.95 | 1.01 / 1.00 | 0.96 / 1.16 |
| conv3 | 1.05 | 1.06 / 1.04 | 1.22 / 0.69 | 0.93 / 1.52 | 1.07 / 1.00 | 1.08 / 1.02 | 0.98 / 1.28 |
| fc1 | 1.01 | 1.01 / 1.01 | 1.01 / 0.99 | 1.00 / 1.03 | 1.01 / 1.01 | 1.03 / 1.00 | 1.00 / 1.04 |
| fc2 | 1.01 | 1.01 / 1.01 | 1.02 / 1.00 | 1.01 / 1.03 | 1.01 / 1.01 | 1.05 / 1.00 | 1.00 / 1.06 |

## Whole network (layers run sequentially on one array)

| Dataflow | Cycles | Energy | Energy without MainMemory |
| --- | ---: | ---: | ---: |
| ws | 59,693 | 10,024,188 | 3,456,988 |
| os | 52,096 | 9,625,148 | 3,057,948 |
