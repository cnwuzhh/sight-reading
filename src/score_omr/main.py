"""Command-line interface for score_omr (recognize, analyze, validate, render, retry, doctor, resume, web)."""

from __future__ import annotations

import argparse
import json
import logging
import sys
from pathlib import Path
from typing import Any

from .config import Config
from .environment import inspect_environment
from .musescore_renderer import MuseScoreRenderer
from .pipeline import OMRPipeline
from .score_validator import ScoreValidator
from .visual_validator import VisualValidator


def _setup_logging(verbose: bool = False) -> None:
    level = logging.DEBUG if verbose else logging.INFO
    logging.basicConfig(
        level=level,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )


def _cmd_doctor(args: argparse.Namespace) -> int:
    cfg = Config.load(config_path=args.config)
    info = inspect_environment(cfg)
    print(json.dumps(info, indent=2, ensure_ascii=False))
    return 0


def _cmd_analyze(args: argparse.Namespace) -> int:
    cfg = Config.load(config_path=args.config)
    pipe = OMRPipeline(cfg, work_dir=args.work_dir)
    res = pipe.analyze_only(args.input, args.output, manifest_path=args.manifest)
    print(
        json.dumps(
            {
                "page_count": res["document"]["page_count"],
                "piece_count": len(res["pieces"]),
                "manifest_path": res["manifest_path"],
                "layout_path": res["layout_path"],
            },
            indent=2,
            ensure_ascii=False,
        )
    )
    return 0


def _cmd_recognize(args: argparse.Namespace) -> int:
    overrides: dict[str, Any] = {}
    if args.auto_split is not None:
        overrides.setdefault("segmentation", {})["auto_split"] = args.auto_split
    if args.merge_pages is not None:
        overrides.setdefault("segmentation", {})["merge_cross_page"] = args.merge_pages
    if args.polyphony is not None:
        overrides.setdefault("recognition", {})["polyphony"] = args.polyphony
    if args.validate is not None:
        overrides.setdefault("validation", {})["visual_comparison"] = args.validate
    if args.workers is not None:
        overrides.setdefault("performance", {})["workers"] = args.workers

    cfg = Config.load(config_path=args.config, cli_overrides=overrides)
    pipe = OMRPipeline(cfg, work_dir=args.work_dir)
    res = pipe.run(args.input, args.output, manifest_path=args.manifest)
    print(json.dumps(res, indent=2, ensure_ascii=False))
    return 0


def _cmd_validate(args: argparse.Namespace) -> int:
    cfg = Config.load(config_path=args.config)
    validator = ScoreValidator(cfg)
    result = validator.validate(args.score)
    if args.source:
        src_p = Path(args.source)
        src_imgs = (
            sorted(src_p.glob("*.png")) + sorted(src_p.glob("*.jpg"))
            if src_p.is_dir()
            else [src_p]
        )
        vis = VisualValidator().validate(src_imgs, [], result)
        result["visual_validation"] = vis

    if args.output:
        out_p = Path(args.output)
        if out_p.suffix.lower() == ".json":
            out_p.parent.mkdir(parents=True, exist_ok=True)
            out_p.write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8")
        else:
            out_p.mkdir(parents=True, exist_ok=True)
            (out_p / "validation.json").write_text(
                json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8"
            )
    print(json.dumps(result, indent=2, ensure_ascii=False))
    return 0 if result.get("xml_valid") else 1


def _cmd_render(args: argparse.Namespace) -> int:
    cfg = Config.load(config_path=args.config)
    renderer = MuseScoreRenderer(cfg)
    score_p = Path(args.score)
    report = renderer.render_piece(score_p, args.output, stem=score_p.stem)
    print(json.dumps(report.to_dict(), indent=2, ensure_ascii=False))
    return 0 if report.success else 1


def _cmd_retry(args: argparse.Namespace) -> int:
    proj = Path(args.project).resolve()
    state_p = proj / "work" / "project_state.json"
    if not state_p.exists():
        print(f"Project state not found: {state_p}", file=sys.stderr)
        return 1
    state = json.loads(state_p.read_text(encoding="utf-8"))
    cfg = Config.load(config_path=args.config, cli_overrides={"performance": {"cache": False}})
    pipe = OMRPipeline(cfg, work_dir=proj / "work")
    res = pipe.run(
        state["input_path"],
        state["output_dir"],
        manifest_path=state.get("manifest_path"),
        only_piece_id=args.piece,
    )
    print(json.dumps(res, indent=2, ensure_ascii=False))
    return 0


def _cmd_resume(args: argparse.Namespace) -> int:
    proj = Path(args.project).resolve()
    state_p = proj / "work" / "project_state.json"
    if not state_p.exists():
        print(f"Project state not found: {state_p}", file=sys.stderr)
        return 1
    state = json.loads(state_p.read_text(encoding="utf-8"))
    cfg = Config.load(
        config_path=args.config, cli_overrides={"performance": {"resume": True, "cache": True}}
    )
    pipe = OMRPipeline(cfg, work_dir=proj / "work")
    res = pipe.run(
        state["input_path"],
        state["output_dir"],
        manifest_path=state.get("manifest_path"),
    )
    print(json.dumps(res, indent=2, ensure_ascii=False))
    return 0


def _cmd_web(args: argparse.Namespace) -> int:
    import uvicorn

    from .web_app import create_app

    app = create_app(project_dir=args.project, config_path=args.config)
    uvicorn.run(app, host=args.host, port=args.port)
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="score_omr",
        description="Local open-source intelligent sheet music OMR, segmentation, validation, and rendering CLI.",
    )
    parser.add_argument("--config", default=None, help="Optional YAML config file path")
    parser.add_argument("-v", "--verbose", action="store_true", help="Enable debug logging")

    sub = parser.add_subparsers(dest="command", required=True)

    # doctor
    p_doc = sub.add_parser("doctor", help="Inspect local environment and tool versions")
    p_doc.set_defaults(func=_cmd_doctor)

    # analyze
    p_an = sub.add_parser("analyze", help="Analyze page layout and detect piece boundaries only")
    p_an.add_argument("--input", required=True, help="Input image, PDF, or folder")
    p_an.add_argument("--output", required=True, help="Output directory for manifest & layout JSON")
    p_an.add_argument("--manifest", default=None, help="Optional existing manifest.json")
    p_an.add_argument("--work-dir", default=None, help="Optional working directory")
    p_an.set_defaults(func=_cmd_analyze)

    # recognize
    p_rec = sub.add_parser("recognize", help="Run full OMR recognition, validation, and rendering")
    p_rec.add_argument("--input", required=True, help="Input image, PDF, or folder")
    p_rec.add_argument("--output", required=True, help="Output directory")
    p_rec.add_argument("--manifest", default=None, help="Optional manual boundary manifest.json")
    p_rec.add_argument("--work-dir", default=None, help="Optional working directory")
    p_rec.add_argument("--auto-split", action=argparse.BooleanOptionalAction, default=None)
    p_rec.add_argument("--merge-pages", action=argparse.BooleanOptionalAction, default=None)
    p_rec.add_argument("--polyphony", default=None, choices=["auto", "mono", "poly"])
    p_rec.add_argument("--validate", action=argparse.BooleanOptionalAction, default=None)
    p_rec.add_argument("--workers", type=int, default=None)
    p_rec.set_defaults(func=_cmd_recognize)

    # validate
    p_val = sub.add_parser("validate", help="Validate an existing MusicXML file")
    p_val.add_argument("--score", required=True, help="Path to MusicXML file")
    p_val.add_argument("--source", default=None, help="Optional source image or folder")
    p_val.add_argument("--output", default=None, help="Optional output directory or JSON path")
    p_val.set_defaults(func=_cmd_validate)

    # render
    p_ren = sub.add_parser("render", help="Render MusicXML using local MuseScore Studio 4")
    p_ren.add_argument("--score", required=True, help="Path to MusicXML file")
    p_ren.add_argument("--output", required=True, help="Output directory")
    p_ren.set_defaults(func=_cmd_render)

    # retry
    p_ret = sub.add_parser("retry", help="Reprocess a single piece in an existing project")
    p_ret.add_argument("--project", required=True, help="Project root directory containing work/")
    p_ret.add_argument("--piece", required=True, help="Piece ID (e.g., 005)")
    p_ret.set_defaults(func=_cmd_retry)

    # resume
    p_res = sub.add_parser("resume", help="Resume a batch recognition project from cache")
    p_res.add_argument("--project", required=True, help="Project root directory containing work/")
    p_res.set_defaults(func=_cmd_resume)

    # web
    p_web = sub.add_parser("web", help="Launch local FastAPI human review web interface")
    p_web.add_argument("--project", default=".", help="Project directory")
    p_web.add_argument("--host", default="127.0.0.1")
    p_web.add_argument("--port", type=int, default=8765)
    p_web.set_defaults(func=_cmd_web)

    return parser


def cli_main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    _setup_logging(args.verbose)
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(cli_main())
