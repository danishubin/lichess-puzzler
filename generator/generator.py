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
from chess.engine import SimpleEngine, Mate, Cp, Score, PovScore
from chess.pgn import Game, ChildNode
from typing import List, Optional, Union, Set
from util import get_next_move_pair, material_count, material_diff, is_up_in_material, maximum_castling_rights, win_chances, count_mates
from server import Server
from annotator import annotate_game

version = 50

logger = logging.getLogger(__name__)
logging.basicConfig(format='%(asctime)s %(levelname)-4s %(message)s', datefmt='%m/%d %H:%M')

pair_limit = chess.engine.Limit(depth = 15, time = 15, nodes = 25_000_000)
mate_defense_limit = chess.engine.Limit(depth = 15, time = 10, nodes = 8_000_000)

mate_soon = Mate(15)

class Generator:
    # def __init__(self, engine: SimpleEngine, server: Server):
    def __init__(self, engine: SimpleEngine):
        self.engine = engine
        # self.server = server
        self.tb     = TbChecker(logger)

    def is_valid_mate_in_one(self, pair: NextMovePair) -> bool:
        if pair.best.score != Mate(1):
            return False
        non_mate_win_threshold = 0.6
        if not pair.second or win_chances(pair.second.score) <= non_mate_win_threshold:
            return True
        if pair.second.score == Mate(1):
            # if there's more than one mate in one, gotta look if the best non-mating move is bad enough
            logger.debug('Looking for best non-mating move...')
            mates = count_mates(copy.deepcopy(pair.node.board()))
            info = self.engine.analyse(pair.node.board(), multipv = mates + 1, limit = pair_limit)
            scores =  [pv["score"].pov(pair.winner) for pv in info]
            # the first non-matein1 move is the last element
            if scores[-1] < Mate(1) and win_chances(scores[-1]) > non_mate_win_threshold:
                    return False
            return True
        return False

    # is pair.best the only continuation?
    def is_valid_attack(self, pair: NextMovePair) -> bool:
        return (
            pair.second is None or
            (isinstance(pair, TbPair) and pair.only_winning_move) or
            self.is_valid_mate_in_one(pair) or
            win_chances(pair.best.score) >= win_chances(pair.second.score) + 0.5
        )

    def get_next_pair(self, node: ChildNode, winner: Color, looking_for_mate: bool) -> Optional[NextMovePair]:
        pair = self.tb.get_only_winning_move(node, winner, looking_for_mate=looking_for_mate) or get_next_move_pair(self.engine, node, winner, pair_limit)
        if node.board().turn == winner and not self.is_valid_attack(pair):
            logger.debug("No valid attack {}".format(pair))
            return None
        return pair

    def get_next_move(self, node: ChildNode, limit: chess.engine.Limit) -> Optional[Move]:
        result = self.engine.play(node.board(), limit = limit)
        return result.move if result else None

    def cook_mate(self, node: ChildNode, winner: Color) -> Optional[List[Move]]:

        board = node.board()

        if board.is_game_over():
            return []

        if board.turn == winner:
            pair = self.get_next_pair(node, winner,looking_for_mate=True)
            if not pair:
                return None
            if pair.best.score < mate_soon:
                logger.debug("Best move is not a mate, we're probably not searching deep enough")
                return None
            move = pair.best.move
        else:
            next = self.get_next_move(node, mate_defense_limit)
            if not next:
                return None
            move = next

        follow_up = self.cook_mate(node.add_main_variation(move), winner)

        if follow_up is None:
            return None

        return [move] + follow_up


    def cook_advantage(self, node: ChildNode, winner: Color) -> Optional[List[NextMovePair]]:

        board = node.board()

        if board.is_repetition(2):
            logger.debug("Found repetition, canceling")
            return None

        pair = self.get_next_pair(node, winner,looking_for_mate=False)
        if not pair:
            return []
        if pair.best.score < Cp(200):
            logger.debug("Not winning enough, aborting")
            return None

        follow_up = self.cook_advantage(node.add_main_variation(pair.best.move), winner)

        if follow_up is None:
            return None

        return [pair] + follow_up


    def analyze_game(self, game: Game, tier: int) -> Optional[Puzzle]:

        logger.debug(f'Analyzing tier {tier} {game.headers.get("Site")}...')

        prev_score: Score = Cp(20)
        seen_epds: Set[str] = set()
        board = game.board()
        skip_until_irreversible = False

        for node in game.mainline():
            if skip_until_irreversible:
                if board.is_irreversible(node.move):
                    skip_until_irreversible = False
                    seen_epds.clear()
                else:
                    board.push(node.move)
                    continue

            current_eval = node.eval()

            if not current_eval:
                logger.debug("Skipping game without eval on ply {}".format(node.ply()))
                return None

            board.push(node.move)
            epd = board.epd()
            if epd in seen_epds:
                skip_until_irreversible = True
                continue
            seen_epds.add(epd)

            if board.castling_rights != maximum_castling_rights(board):
                continue

            #print("Analyzing position")
            result = self.analyze_position(node, prev_score, current_eval, tier)
            # #print(result)

            if isinstance(result, Puzzle):
                return result

            prev_score = -result

        logger.debug("Found nothing from {}".format(game.headers.get("Site")))

        return None


    def analyze_position(self, node: ChildNode, prev_score: Score, current_eval: PovScore, tier: int) -> Union[Puzzle, Score]:

        board = node.board()
        winner = board.turn
        score = current_eval.pov(winner)

        if board.legal_moves.count() < 2:
            return score

        game_url = node.game().headers.get("Site")

        logger.debug("{} {} to {}".format(node.ply(), node.move.uci() if node.move else None, score))
        prev_cp = prev_score.score(mate_score=10000)
        curr_cp = score.score(mate_score=10000)

        if prev_score > Cp(300) and score < mate_soon:
            logger.debug("{} Too much of a winning position to start with {} -> {}".format(node.ply(), prev_score, score))
            #print("too much of a winning position")
            return score
        if is_up_in_material(board, winner):
            #print("already up in material")
            logger.debug("{} already up in material {} {} {}".format(node.ply(), winner, material_count(board, winner), material_count(board, not winner)))
            return score
        elif score >= Mate(1) and tier < 3:
            #print("mate in one")
            logger.debug("{} mate in one".format(node.ply()))
            return score
        elif score > mate_soon:
            #print("mate, probing")
            logger.debug("Mate {}#{} Probing...".format(game_url, node.ply()))
            # if self.server.is_seen_pos(node):
            #     logger.debug("Skip duplicate position")
            #     return score
            mate_solution = self.cook_mate(copy.deepcopy(node), winner)
            if mate_solution is None or (tier == 1 and len(mate_solution) == 3):
                return score
            return Puzzle(node, mate_solution, 999999999)
        elif abs(curr_cp - prev_cp) >= 200 or win_chances(score) >= win_chances(prev_score) + 0.6:
            # if score < Cp(400) and material_diff(board, winner) > -1:
            #     #print(material_diff(board, winner))
            #     logger.debug("Not clearly winning and not from being down in material, aborting")
            #     #print("not clearly winning and not from being down in material")
            #     return score
            logger.debug("Advantage {}#{} {} -> {}. Probing...".format(game_url, node.ply(), prev_score, score))
            puzzle_node = copy.deepcopy(node)
            solution : Optional[List[NextMovePair]] = self.cook_advantage(puzzle_node, winner)
            if not solution:
                return score
            while len(solution) % 2 == 0 or not solution[-1].second:
                if not solution[-1].second:
                    logger.debug("Remove final only-move")
                solution = solution[:-1]
            if not solution or len(solution) == 1 :
                logger.debug("Discard one-mover")
                return score
            if tier < 3 and len(solution) == 3:
                logger.debug("Discard two-mover")
                return score
            cp = solution[len(solution) - 1].best.score.score()
            return Puzzle(node, [p.best.move for p in solution], 999999998 if cp is None else cp)
        else:
            return score


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog='generator.py',
        description='takes a pgn file and produces chess puzzles')
    parser.add_argument("--file", "-f", help="input PGN file", required=True, metavar="FILE.pgn")
    parser.add_argument("--engine", "-e", help="analysis engine", default="./stockfish")
    parser.add_argument("--threads", "-t", help="count of cpu threads for engine searches", default="4")
    parser.add_argument("--url", "-u", help="URL where to post puzzles", default="http://localhost:8000")
    parser.add_argument("--token", help="Server secret token", default="changeme")
    parser.add_argument("--skip", help="How many games to skip from the source", default="0")
    parser.add_argument("--verbose", "-v", help="increase verbosity", action="count")
    parser.add_argument("--parts", help="how many parts", default="8")
    parser.add_argument("--part", help="which one of the parts", default="0")

    return parser.parse_args()


def make_engine(executable: str, threads=None) -> SimpleEngine:
    engine = SimpleEngine.popen_uci(executable)
    return engine


def open_file(file: str):
    if file.endswith(".zst"):
        return zstandard.open(file, "rt")
    return open(file)

from io import StringIO

def process_games(file: str, engine_path: str) -> None:
    """
    Reads games from a PGN file, annotates them with engine evals,
    analyzes them, and generates puzzles.
    """
    engine = make_engine(engine_path)
    generator = Generator(engine)

    game_id = 0

    try:
        with open(file, "r", encoding="latin-1") as pgn_file:
            while True:
                pgn = chess.pgn.read_game(pgn_file)
                if pgn is None:
                    break

                game_id += 1
                print(game_id)

                # ----------------------------
                # Annotate the full game
                # ----------------------------
                try:
                    annotated_pgn_str = annotate_game(pgn, engine)
                except Exception as e:
                    logger.error(f"Annotation failed on game {game_id}: {e}")
                    continue

                # ----------------------------
                # Parse annotated PGN safely
                # ----------------------------
                annotated_game = chess.pgn.read_game(
                    StringIO(annotated_pgn_str)
                )

                if annotated_game is None:
                    logger.error(f"Failed to parse annotated game {game_id}")
                    continue

                # ----------------------------
                # Compute tier from headers + comments
                # ----------------------------
                tier = 4
                has_master = False

                for key in ("WhiteTitle", "BlackTitle"):
                    title = annotated_game.headers.get(key)
                    if title and "BOT" not in title:
                        has_master = True

                for line in annotated_pgn_str.splitlines():
                    r_tier = util.rating_tier(line)
                    t_tier = util.time_control_tier(line)

                    if r_tier is not None:
                        tier = min(tier, r_tier)
                    elif t_tier is not None:
                        tier = min(tier, t_tier)

                # Slight bump if engine evals exist
                if "%eval" in annotated_pgn_str and has_master:
                    tier += 1

                # ----------------------------
                # Analyze game for puzzles
                # ----------------------------
                try:
                    puzzle = generator.analyze_game(annotated_game, tier)
                    if puzzle is not None:
                        print("White:", annotated_game.headers.get("White"))
                        print("Black:", annotated_game.headers.get("Black"))
                        print(f"{game_id}, {puzzle}")
                        print("---------------")
                except Exception as e:
                    logger.error(f"Exception on game {game_id}: {e}")

    except KeyboardInterrupt:
        sys.exit(1)

    finally:
        engine.close()

# Example usage:
if __name__ == "__main__":
    process_games("1953.pgn", "stockfish-windows-x86-64-avx2.exe")