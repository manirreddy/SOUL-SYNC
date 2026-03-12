import yt_dlp

ydl_opts = {'format': 'bestaudio'}
with yt_dlp.YoutubeDL(ydl_opts) as ydl:
    info = ydl.extract_info("ytsearch:Arijit Singh Kesariya", download=False)
    print(info['entries'][0]['title'])
