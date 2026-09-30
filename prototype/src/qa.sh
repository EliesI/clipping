#!/bin/sh
# Planche de contrôle : une image toutes les 1.5 s, sur toute la durée de chaque clip
mkdir -p output/qa
for f in output/*.mp4; do
  id=$(basename "$f" .mp4)
  dur=$(ffprobe -v error -show_entries format=duration -of csv=p=0 "$f")
  rows=$(python3 -c "import math;print(math.ceil($dur/1.5/10))")
  ffmpeg -v error -y -i "$f" -vf "fps=2/3,scale=216:-1,drawtext=fontfile=/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf:text='%{pts\:hms}':x=4:y=4:fontsize=14:fontcolor=yellow:box=1:boxcolor=black,tile=10x$rows" -frames:v 1 "output/qa/$id.png"
done
