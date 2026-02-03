import requests

url = "https://lichess.org/api/games/user/shubindani"

with requests.get(url, stream=True) as resp:
    with open("games.pgn", "wb") as f:
        for chunk in resp.iter_content(chunk_size=8192):
            f.write(chunk)
