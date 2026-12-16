"""Run the fixture with HTTP OAuth or local stdio."""

import argparse

from . import Mailbox

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("--stdio", action="store_true")
parser.add_argument("--oauth", action="store_true")
parser.add_argument("--port", type=int, default=8765)
args = parser.parse_args()
if args.stdio and args.oauth:
    parser.error("OAuth requires HTTP")
Mailbox().server(oauth=args.oauth, port=args.port).run(
    transport="stdio" if args.stdio else "streamable-http"
)
