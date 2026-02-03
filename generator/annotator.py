import io
import logging
import argparse
import chess
import chess.pgn
import chess.engine
import copy
import sys
import util
import zstandard
from model import Puzzle, NextMovePair, TbPair
from tb import TbChecker
from io import StringIO
from chess import Move, Color
from chess.engine import SimpleEngine

# def make_engine(executable: str, threads=None) -> SimpleEngine:
#     engine = SimpleEngine.popen_uci(executable)
#     # engine.configure({'Threads': threads})
#     return engine

# pgn = '''[Event "rated blitz game"]
# [Site "https://lichess.org/nQL5tWwE"]
# [Date "2021.09.08"]
# [Round "-"]
# [White "SweetDisaster"]
# [Black "shubindani"]
# [Result "1-0"]
# [GameId "nQL5tWwE"]
# [UTCDate "2021.09.08"]
# [UTCTime "02:35:13"]
# [WhiteElo "2160"]
# [BlackElo "2141"]
# [WhiteRatingDiff "+5"]
# [BlackRatingDiff "-23"]
# [BlackTitle "NM"]
# [Variant "Standard"]
# [TimeControl "180+2"]
# [ECO "C01"]
# [Opening "French Defense: Exchange Variation"]
# [Termination "Normal"]
# [Annotator "lichess.org"]

# 1. e4 e6 2. d4 d5 3. exd5 exd5 4. Nf3 { C01 French Defense: Exchange Variation } Nf6 5. h3 Bd6 6. Bd3 O-O 7. O-O Nc6 8. Bg5 h6 9. Bh4 g5 10. Bg3 Bxg3 11. fxg3 Ne4 12. Bxe4?? { (0.61 → -1.99) Blunder. Qe1 was best. } (12. Qe1) 12... dxe4 13. Ne5 Nxe5?? { (-2.40 → -0.16) Blunder. Qxd4+ was best. } (13... Qxd4+) 14. dxe5 Qxd1 15. Rxd1 Re8 16. Nc3 Bf5 17. g4 Bg6 18. Nd5 Rxe5 19. Nxc7 Rc8 20. Rd7 e3 21. c3?? { (-0.51 → -6.89) Blunder. c4 was best. } (21. c4 Be4) 21... Bc2?? { (-6.89 → 0.11) Blunder. Be4 was best. } (21... Be4) 22. Re1 Ba4 23. Nd5?? { (0.00 → -7.69) Blunder. Rd5 was best. } (23. Rd5 Re7 24. Rd4 Rcxc7 25. Rxa4 Rcd7 26. Rxa7 Rd2 27. b3 Rc2 28. c4 Rb2 29. Ra3 Re4) 23... Bxd7 24. Nf6+ Kg7 25. Nxd7 Rd8?? { (-7.83 → 6.92) Blunder. Re6 was best. } (25... Re6 26. a4 Rc7 27. Nb8 Rce7 28. a5 Rd6 29. Kf1 Ree6 30. b4 Rd8 31. Ke2 Rxb8 32. Rd1) 26. Nxe5 Rd2 27. Nc4 Rc2 28. Rxe3 b5 29. Nd6 Rxb2 30. Re7 Kf6 31. Rxa7 Ke6 32. Nxf7 Rc2 33. Nxh6 Rxc3 34. Nf7 b4 35. Nxg5+ Kf6 36. Ne4+ { Black resigns. } 1-0'''

# engine = make_engine("stockfish-windows-x86-64-avx2.exe")


def annotate_game(game, engine):
    # output = []

    # for line in pgn.split("\n"):
    #     if not line.startswith("1. "):
    #         output.append(line)
    #         continue
        
    # pgn = io.StringIO(pgn)
    # game = chess.pgn.read_game(pgn)

    if game is None:
        return "Game not found"
    
    board = game.board()
    node = game

    # Step through the mainline moves
    for move in game.mainline_moves():
        board.push(move)
        # Advance the node to the current move's node
        node = node.variation(move)
        
        # Analyze position
        info = engine.analyse(board, chess.engine.Limit(time=0.1))
        # score = info["score"].white()  # Score from White's perspective
        
        # Use set_eval for standard [%eval ...] annotation
        # 'depth' is optional but helps GUIs show more info
        node.set_eval(info["score"])
            
    # output.append(str(game))
    return str(game)

# print(annotate_game(pgn, engine))
# engine.close()
