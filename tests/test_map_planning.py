import json
import unittest
from pathlib import Path

from mod_factory.modules.world import map_asset_errors, map_planning_context, map_point_errors


ROOM = Path(__file__).resolve().parents[1] / "examples/playtests/assets/tide-room.tmx"


def tilemap(width, height, floor, buildings=None):
    def layer(name, cells):
        return f'<layer name="{name}"><data encoding="csv">{cells}</data></layer>'

    layers = layer("Back", floor)
    if buildings is not None:
        layers += layer("Buildings", buildings)
    return (f'<map orientation="orthogonal" width="{width}" height="{height}" tilewidth="16" tileheight="16">'
            f'<tileset firstgid="1"><image source="tiles.png"/></tileset>{layers}</map>').encode()


class MapPlanningTest(unittest.TestCase):
    def test_planner_uses_tide_room_tiles_and_reports_each_wrong_coordinate(self):
        data = ROOM.read_bytes()
        grid = map_planning_context(data)
        self.assertEqual((grid["width"], grid["height"]), (12, 9))
        second = next(row for row in grid["rows"] if row["y"][0] <= 2 <= row["y"][1])
        self.assertEqual(second["standable_x"], [[1, 1], [3, 5], [7, 10]])
        self.assertEqual(second["interactive_x"], [[0, 0], [2, 2], [6, 6], [11, 11]])
        valid = {"arrive_x": 4, "arrive_y": 5, "exit_x": 4, "exit_y": 6}
        self.assertEqual(map_point_errors(valid, grid, stands=[(3, 2)], interactions=[(6, 2)]), [])
        wrong = {**valid, "arrive_x": 2, "arrive_y": 2, "exit_x": -1}
        options = {"stands": [(3, 0), (3, 0)], "interactions": [(3, 2)]}
        errors = map_point_errors(wrong, json.loads(json.dumps(grid)), **options)
        self.assertEqual(len(errors), 4)
        for message, coordinate in zip(errors, ["到达点 (2, 2)", "出口 (-1, 6)", "站位 (3, 0)", "交互点 (3, 2)"]):
            self.assertIn(coordinate, message)
        self.assertIn("小地图内", errors[1])
        self.assertIn("已有的 Buildings 图块", errors[-1])
        self.assertEqual(map_asset_errors(wrong, {"assets/map.tmx": data}, **options), errors)

    def test_empty_floor_and_building_tiles_have_distinct_uses(self):
        data = tilemap(5, 2, "1,0,1,1,0,1,0,1,1,0", "0,0,2,0,6,0,0,2,0,6")
        expected = [{"y": [0, 1], "standable_x": [[0, 0], [3, 3]], "interactive_x": [[2, 2], [4, 4]]}]
        grid = map_planning_context(data)
        self.assertEqual(grid["rows"], expected)
        plan = {"arrive_x": 0, "arrive_y": 0, "exit_x": 3, "exit_y": 1}
        for y in range(2):
            for x in range(5):
                with self.subTest(x=x, y=y):
                    self.assertEqual(not map_point_errors(plan, grid, stands=[(x, y)]), x in (0, 3))
                    self.assertEqual(not map_point_errors(plan, grid, interactions=[(x, y)]), x in (2, 4))

    def test_max_size_without_buildings_fits_one_row_group(self):
        grid = map_planning_context(tilemap(64, 64, ",".join(["1"] * 4096)))
        self.assertEqual(grid["rows"], [{"y": [0, 63], "standable_x": [[0, 63]], "interactive_x": []}])
        plan = {"arrive_x": 0, "arrive_y": 0, "exit_x": 63, "exit_y": 63}
        self.assertEqual(map_point_errors(plan, grid), [])
        self.assertIn("Buildings", map_point_errors(plan, grid, interactions=[(0, 0)])[0])
        self.assertIn("小地图内", map_point_errors(plan, grid, stands=[(64, 63)])[0])

    def test_missing_or_invalid_assets_give_no_planning_context(self):
        sample = tilemap(2, 1, "1,0", "0,4")
        cases = [
            None, b"", b"?", b"<map", b"<!DOCTYPE map>" + sample, sample + b" " * 2_000_000,
            sample.replace(b'width="2"', b'width="65"'), sample.replace(b'height="1"', b'height="z"'),
            sample.replace(b'tilewidth="16"', b'tilewidth="8"'), sample.replace(b'"orthogonal"', b'"isometric"'),
            sample.replace(b"<map ", b'<map infinite="1" '), sample.replace(b"<tileset ", b'<tileset source="file.tsx" '),
            sample.replace(b'"tiles.png"', b'"other.png"'), sample.replace(b'"Back"', b'"Front"'),
            sample.replace(b'"csv"', b'"base64"'), sample.replace(b">1,0<", b">x,0<"),
            sample.replace(b">1,0<", b">-1,0<"), sample.replace(b">1,0<", b">4294967296,0<"),
            sample.replace(b'<data encoding="csv"', b'<data compression="gzip" encoding="csv"'),
            sample.replace(b">0,4<", b">0<"), sample.replace(b'<data encoding="csv">0,4</data>', b''),
        ]
        for index, data in enumerate(cases):
            with self.subTest(case=index):
                self.assertIsNone(map_planning_context(data))
