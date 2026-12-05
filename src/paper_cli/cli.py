"""Argparse command tree, schema introspection, and process entry point."""

from __future__ import annotations

import argparse
import sys
import traceback
from typing import Any

from . import __version__
from .commands import (cmd_cache, cmd_citations, cmd_config, cmd_convert, cmd_export,
                       cmd_fulltext, cmd_get, cmd_health, cmd_mesh, cmd_metrics,
                       cmd_pdf, cmd_references, cmd_search, cmd_similar, cmd_skill,
                       cmd_sources, cmd_trial_get, cmd_trial_search, cmd_verify)
from .config import load_config
from .errors import EXIT_CODES, PaperError, internal, validation
from .http import HttpClient
from .output import dumps, emit_error

PARSER: argparse.ArgumentParser | None = None


class PaperParser(argparse.ArgumentParser):
    """Raise a machine-readable validation error instead of exiting 2 with usage."""

    def error(self, message: str) -> None:  # type: ignore[override]
        raise validation(message, hint=f"Run `{self.prog} --help` for usage.")


def _add_common(parser: argparse.ArgumentParser, *, suppress: bool = False) -> None:
    default = argparse.SUPPRESS if suppress else None
    parser.add_argument("--format", choices=["json", "md", "text", "ndjson"],
                        default=argparse.SUPPRESS if suppress else "json",
                        help="Output format (default: json).")
    parser.add_argument("--pretty", action="store_true",
                        default=argparse.SUPPRESS if suppress else False,
                        help="Indent JSON.")
    parser.add_argument("--fields", default=default,
                        help="Comma-separated fields to keep in record output.")
    parser.add_argument("--no-cache", action="store_true",
                        default=argparse.SUPPRESS if suppress else False,
                        help="Bypass the on-disk cache.")
    parser.add_argument("--timeout", type=float, default=default,
                        help="Per-request timeout in seconds (default: 20).")
    parser.add_argument("--retries", type=int, default=default,
                        help="Retries for retryable failures (default: 2).")
    parser.add_argument("--email", default=default,
                        help="Contact email for NCBI/Unpaywall polite pools.")
    parser.add_argument("--quiet", action="store_true",
                        default=argparse.SUPPRESS if suppress else False,
                        help="Suppress stderr progress.")
    parser.add_argument("--verbose", action="store_true",
                        default=argparse.SUPPRESS if suppress else False,
                        help="Log requests and retries to stderr.")


def _common_parent() -> argparse.ArgumentParser:
    parent = PaperParser(add_help=False)
    _add_common(parent, suppress=True)
    return parent


def _add_id_type(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--id-type", choices=["auto", "doi", "pmid", "pmcid", "arxiv",
                                             "openalex", "semantic", "nct"],
                        default="auto", help="Force the identifier type (default: auto).")


def build_parser() -> argparse.ArgumentParser:
    global PARSER
    common = _common_parent()
    parser = PaperParser(
        prog="paper",
        description="Agent-native literature CLI: search, resolve, read, cite, export. "
                    "JSON by default; errors are machine-readable.",
        epilog="Examples:\n"
               "  paper search \"CRISPR base editing\" --source fast --limit 5\n"
               "  paper get 10.1038/nature14539\n"
               "  paper fulltext PMC8371605 --section methods\n"
               "  paper citations PMID:26017442 --limit 10\n"
               "  paper export 10.1038/nature14539 --style bibtex\n"
               "  paper schema search\n",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    _add_common(parser)
    parser.add_argument("--version", action="version", version=f"paper {__version__}")
    sub = parser.add_subparsers(dest="command", metavar="COMMAND")

    # search
    p = sub.add_parser("search", parents=[common],
                       help="Search multiple sources, deduplicate, rank.",
                       formatter_class=argparse.RawDescriptionHelpFormatter,
                       epilog="Examples:\n"
                              "  paper search \"deep learning\" --source fast\n"
                              "  paper search \"Alzheimer\" --year-from 2023 --type review --oa\n")
    p.set_defaults(func=cmd_search)
    p.add_argument("query", nargs="?", default="", help="Search query (PubMed/EPMC syntax supported).")
    p.add_argument("-s", "--source", default="all",
                   help="all|fast|fastest|biomed or comma-separated source names.")
    p.add_argument("-n", "--limit", type=int, default=10, help="Max results (default: 10).")
    p.add_argument("--offset", type=int, default=0)
    p.add_argument("--sort", choices=["relevance", "citations", "date"], default="relevance")
    p.add_argument("--year-from", "--since", dest="year_from", help="YYYY or YYYY-MM-DD.")
    p.add_argument("--year-to", "--until", dest="year_to", help="YYYY or YYYY-MM-DD.")
    p.add_argument("--type", help="review|article|preprint|clinical-trial|meta-analysis|...")
    p.add_argument("--oa", action="store_true", help="Open access only.")
    p.add_argument("--no-preprints", action="store_true")
    p.add_argument("--exclude-retracted", action="store_true")
    p.add_argument("--author", help="Author name filter.")
    p.add_argument("--journal", help="Journal name filter.")
    p.add_argument("--mesh", help="MeSH term filter (PubMed/Europe PMC).")
    p.add_argument("--min-citations", type=int)
    p.add_argument("--max-per-source", type=int, help="Per-source quota before dedupe.")
    p.add_argument("--full", action="store_true", help="Full abstracts/authors (default: compact).")
    p.add_argument("--no-dedupe", action="store_true")

    # get
    p = sub.add_parser("get", parents=[common], help="Resolve one or more IDs to full records.")
    p.set_defaults(func=cmd_get)
    p.add_argument("ids", nargs="*", help="DOI, PMID, PMCID, arXiv, OpenAlex, S2, or NCT IDs.")
    p.add_argument("--ids-file", help="Read identifiers from a file (one per line).")
    _add_id_type(p)
    p.add_argument("--with", dest="with_", action="append",
                   help="Enrich with oa and/or metrics (comma-separated or repeatable).")

    # fulltext
    p = sub.add_parser("fulltext", parents=[common], help="Open-access full text by section.")
    p.set_defaults(func=cmd_fulltext)
    p.add_argument("id")
    _add_id_type(p)
    p.add_argument("--section", help="Section path (2, 2.1) or heading substring.")
    p.add_argument("--outline", action="store_true", help="List sections only.")
    p.add_argument("--max-chars", type=int, default=20000, help="Character budget (0 = unlimited).")
    p.add_argument("--via", choices=["auto", "epmc", "pmc", "arxiv", "pdf"], default="auto")

    # pdf
    p = sub.add_parser("pdf", parents=[common], help="Download a legal open-access PDF.")
    p.set_defaults(func=cmd_pdf)
    p.add_argument("id")
    _add_id_type(p)
    p.add_argument("--out", help="Destination path (default: papers/<title>.pdf).")
    p.add_argument("--dry-run", action="store_true", help="Only list candidate URLs.")
    p.add_argument("--max-bytes", type=int, default=50 * 1024 * 1024)

    # citations / references / similar
    for name, fn, text in (("citations", cmd_citations, "Papers citing this record."),
                           ("references", cmd_references, "Papers referenced by this record."),
                           ("similar", cmd_similar, "Related papers.")):
        p = sub.add_parser(name, parents=[common], help=text)
        p.set_defaults(func=fn)
        p.add_argument("id")
        _add_id_type(p)
        p.add_argument("-n", "--limit", type=int, default=20)
        p.add_argument("--offset", type=int, default=0)
        p.add_argument("--provider", choices=["auto", "europepmc", "openalex", "crossref", "semantic"],
                       default="auto")
        p.add_argument("--sort", choices=["relevance", "citations", "date"], default="relevance")
        p.add_argument("--no-resolve", action="store_true", help="Return IDs only (cheaper).")

    # metrics
    p = sub.add_parser("metrics", parents=[common], help="Citation metrics (iCite/OpenAlex).")
    p.set_defaults(func=cmd_metrics)
    p.add_argument("id")
    _add_id_type(p)

    # verify
    p = sub.add_parser("verify", parents=[common], help="Verify a citation's fields against sources.")
    p.set_defaults(func=cmd_verify)
    p.add_argument("id", nargs="?", help="Identifier to resolve.")
    p.add_argument("--title")
    p.add_argument("--year", type=int)
    p.add_argument("--author")
    p.add_argument("--journal")
    p.add_argument("--doi")
    p.add_argument("--pmid")

    # export
    p = sub.add_parser("export", parents=[common], help="Export resolved records.")
    p.set_defaults(func=cmd_export)
    p.add_argument("ids", nargs="*")
    p.add_argument("--ids-file")
    p.add_argument("--style", choices=["bibtex", "ris", "csl-json", "nbib"], default="bibtex")
    p.add_argument("--out", help="Write to a file instead of returning content.")

    # convert
    p = sub.add_parser("convert", parents=[common], help="Convert DOI/PMID/PMCID/arXiv/OpenAlex IDs.")
    p.set_defaults(func=cmd_convert)
    p.add_argument("ids", nargs="*")
    p.add_argument("--ids-file")

    # mesh
    p = sub.add_parser("mesh", parents=[common], help="Look up MeSH descriptors.")
    p.set_defaults(func=cmd_mesh)
    p.add_argument("term", nargs="?", help="MeSH term to search.")
    p.add_argument("--id", help="MeSH descriptor UI (e.g. D003920).")
    p.add_argument("-n", "--limit", type=int, default=10)

    # trial
    trial = sub.add_parser("trial", parents=[common], help="ClinicalTrials.gov search and lookup.")
    trial_sub = trial.add_subparsers(dest="trial_command", metavar="ACTION")
    p = trial_sub.add_parser("search", parents=[common], help="Search trials.")
    p.set_defaults(func=cmd_trial_search)
    p.add_argument("query", nargs="?", default="")
    p.add_argument("--cond")
    p.add_argument("--intr")
    p.add_argument("--status", help="RECRUITING|COMPLETED|...")
    p.add_argument("--phase", help="PHASE1|PHASE2|PHASE3|PHASE4")
    p.add_argument("--sponsor", help="Sponsor / collaborator name filter.")
    p.add_argument("-n", "--limit", type=int, default=10)
    p.add_argument("--offset", type=int, default=0)
    p = trial_sub.add_parser("get", parents=[common], help="Get a trial by NCT ID.")
    p.set_defaults(func=cmd_trial_get)
    p.add_argument("nct")

    # sources / health
    p = sub.add_parser("sources", parents=[common], help="List sources and capabilities.")
    p.set_defaults(func=cmd_sources)
    p = sub.add_parser("health", parents=[common], help="Probe source connectivity.")
    p.set_defaults(func=cmd_health)

    # cache
    p = sub.add_parser("cache", parents=[common], help="Inspect or clear the local cache.")
    p.set_defaults(func=cmd_cache)
    p.add_argument("action", nargs="?", choices=["stats", "clear"], default="stats")

    # config
    p = sub.add_parser("config", parents=[common], help="Show or initialize configuration.")
    p.set_defaults(func=cmd_config)
    p.add_argument("action", nargs="?", choices=["show", "init"], default="show")
    p.add_argument("--force", action="store_true")

    # skill
    p = sub.add_parser("skill", parents=[common], help="Print the agent playbook (SKILL.md).")
    p.set_defaults(func=cmd_skill)
    p.add_argument("--path", action="store_true")

    # schema
    p = sub.add_parser("schema", parents=[common], help="Machine-readable command/flag schema.")
    p.set_defaults(func=cmd_schema)
    p.add_argument("path", nargs="*", help="Command path, e.g. 'search' or 'trial search'.")

    PARSER = parser
    return parser


def _subparser_map(parser: argparse.ArgumentParser) -> dict[str, argparse.ArgumentParser]:
    for action in parser._actions:
        if isinstance(action, argparse._SubParsersAction):
            return dict(action.choices)
    return {}


def _find_parser(path: str) -> argparse.ArgumentParser:
    assert PARSER is not None
    current = PARSER
    for part in path.split():
        choices = _subparser_map(current)
        if part not in choices:
            raise validation(f"Unknown command path: {path}", param="path",
                             hint="Run `paper schema` to list commands.")
        current = choices[part]
    return current


def _action_schema(action: argparse.Action) -> dict:
    if isinstance(action, (argparse._StoreTrueAction, argparse._StoreFalseAction)):
        type_name = "bool"
    elif action.type is int:
        type_name = "int"
    elif action.type is float:
        type_name = "float"
    else:
        type_name = "str"
    item: dict[str, Any] = {
        "name": action.dest,
        "options": list(action.option_strings),
        "type": type_name,
        "required": bool(action.required),
    }
    if not isinstance(action, (argparse._StoreTrueAction, argparse._StoreFalseAction)):
        if action.nargs is not None:
            item["nargs"] = action.nargs if isinstance(action.nargs, str) else str(action.nargs)
    if action.choices:
        item["choices"] = list(action.choices)
    if action.default is not argparse.SUPPRESS and action.default is not None:
        item["default"] = action.default
    if action.help:
        item["help"] = action.help
    return item


def _parser_schema(parser: argparse.ArgumentParser) -> dict:
    args = []
    for action in parser._actions:
        if isinstance(action, (argparse._HelpAction, argparse._SubParsersAction)):
            continue
        if action.dest in ("func",):
            continue
        args.append(_action_schema(action))
    data: dict[str, Any] = {
        "name": parser.prog,
        "description": parser.description or "",
        "args": args,
    }
    subs = _subparser_map(parser)
    if subs:
        data["subcommands"] = list(subs)
    return data


def cmd_schema(args, cfg, http) -> int:
    assert PARSER is not None
    path = " ".join(args.path or [])
    if path:
        parser = _find_parser(path)
        data = _parser_schema(parser)
    else:
        data = {
            "name": "paper",
            "version": __version__,
            "description": PARSER.description,
            "global_args": [_action_schema(a) for a in PARSER._actions
                            if not isinstance(a, (argparse._HelpAction, argparse._SubParsersAction))
                            and a.dest != "version"],
            "commands": [_parser_schema(p) for p in _subparser_map(PARSER).values()],
            "contract": {
                "success": {"ok": True, "data": "object|array", "meta": "object"},
                "error": {"ok": False, "error": {
                    "type": "validation|not_found|network|upstream|rate_limit|config|unsupported|internal",
                    "message": "string", "hint": "string"}},
                "exit_codes": EXIT_CODES,
                "formats": ["json", "md", "text", "ndjson"],
            },
        }
    print(dumps({"ok": True, "data": data, "meta": {"command": "schema"}},
                pretty=bool(getattr(args, "pretty", False))))
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    try:
        args = parser.parse_args(argv)
    except PaperError as exc:
        return emit_error(exc)
    if not hasattr(args, "func"):
        parser.print_help()
        return 0
    try:
        cfg = load_config(email=getattr(args, "email", None),
                          timeout=getattr(args, "timeout", None),
                          retries=getattr(args, "retries", None),
                          no_cache=bool(getattr(args, "no_cache", False)))
        http = HttpClient(cfg, verbose=bool(getattr(args, "verbose", False)),
                          quiet=bool(getattr(args, "quiet", False)))
        return int(args.func(args, cfg, http) or 0)
    except PaperError as exc:
        return emit_error(exc, pretty=bool(getattr(args, "pretty", False)))
    except KeyboardInterrupt:
        return 130
    except Exception as exc:  # noqa: BLE001
        if getattr(args, "verbose", False):
            traceback.print_exc()
        err = internal(f"{type(exc).__name__}: {exc}",
                       hint="Run with --verbose for a traceback.")
        return emit_error(err, pretty=bool(getattr(args, "pretty", False)))


if __name__ == "__main__":
    raise SystemExit(main())
