#!/usr/bin/env python3
"""
City Map Poster Generator

Command-line entry point: parses arguments, resolves theme, fonts and output
size, then hands the work to render.create_poster. Rendering lives in
render.py, OSM access in osm_fetch.py, typography metrics in layout.py.
"""

import argparse
import json
import os
import sys
from datetime import datetime

from lat_lon_parser import parse

from font_management import load_fonts
from layout import LOGO_POSITIONS, LogoSpec
from osm_fetch import get_coordinates
from presets import DEFAULT_DPI, MAX_PIXELS_PER_SIDE, PRESETS, resolve_size
from render import create_poster
from themes import THEMES_DIR, ThemeError, get_available_themes, load_theme

POSTERS_DIR = "posters"

FILE_ENCODING = "utf-8"

FONTS = load_fonts()


def generate_output_filename(city, theme_name, output_format, preview=False):
    """
    Generate unique output filename with city, theme, and datetime.

    Preview renders get a '_preview' marker before the extension so drafts
    are easy to spot (and delete) next to full-resolution posters.
    """
    if not os.path.exists(POSTERS_DIR):
        os.makedirs(POSTERS_DIR)

    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    city_slug = city.lower().replace(" ", "_")
    ext = output_format.lower()
    suffix = "_preview" if preview else ""
    filename = f"{city_slug}_{theme_name}_{timestamp}{suffix}.{ext}"
    return os.path.join(POSTERS_DIR, filename)


def print_examples():
    """Print usage examples."""
    print("""
City Map Poster Generator
=========================

Usage:
  python create_map_poster.py --city <city> --country <country> [options]

Examples:
  # Iconic grid patterns
  python create_map_poster.py -c "New York" -C "USA" -t noir -d 12000           # Manhattan grid
  python create_map_poster.py -c "Barcelona" -C "Spain" -t warm_beige -d 8000   # Eixample district grid

  # Waterfront & canals
  python create_map_poster.py -c "Venice" -C "Italy" -t blueprint -d 4000       # Canal network
  python create_map_poster.py -c "Amsterdam" -C "Netherlands" -t ocean -d 6000  # Concentric canals
  python create_map_poster.py -c "Dubai" -C "UAE" -t midnight_blue -d 15000     # Palm & coastline

  # Radial patterns
  python create_map_poster.py -c "Paris" -C "France" -t pastel_dream -d 10000   # Haussmann boulevards
  python create_map_poster.py -c "Moscow" -C "Russia" -t noir -d 12000          # Ring roads

  # Organic old cities
  python create_map_poster.py -c "Tokyo" -C "Japan" -t japanese_ink -d 15000    # Dense organic streets
  python create_map_poster.py -c "Marrakech" -C "Morocco" -t terracotta -d 5000 # Medina maze
  python create_map_poster.py -c "Rome" -C "Italy" -t warm_beige -d 8000        # Ancient street layout

  # Coastal cities
  python create_map_poster.py -c "San Francisco" -C "USA" -t sunset -d 10000    # Peninsula grid
  python create_map_poster.py -c "Sydney" -C "Australia" -t ocean -d 12000      # Harbor city
  python create_map_poster.py -c "Mumbai" -C "India" -t contrast_zones -d 18000 # Coastal peninsula

  # River cities
  python create_map_poster.py -c "London" -C "UK" -t noir -d 15000              # Thames curves
  python create_map_poster.py -c "Budapest" -C "Hungary" -t copper_patina -d 8000  # Danube split

  # List themes
  python create_map_poster.py --list-themes

Options:
  --city, -c        City name (required)
  --country, -C     Country name (required)
  --country-label   Override country text displayed on poster
  --theme, -t       Theme name (default: terracotta)
  --all-themes      Generate posters for all themes
  --distance, -d    Map radius in meters (default: 18000)
  --list-themes     List all available themes

Distance guide:
  4000-6000m   Small/dense cities (Venice, Amsterdam old center)
  8000-12000m  Medium cities, focused downtown (Paris, Barcelona)
  15000-20000m Large metros, full city view (Tokyo, Mumbai)

Available themes can be found in the 'themes/' directory.
Generated posters are saved to 'posters/' directory.
""")


def list_themes():
    """List all available themes with descriptions."""
    available_themes = get_available_themes()
    if not available_themes:
        print("No themes found in 'themes/' directory.")
        return

    print("\nAvailable Themes:")
    print("-" * 60)
    for theme_name in available_themes:
        theme_path = os.path.join(THEMES_DIR, f"{theme_name}.json")
        try:
            with open(theme_path, "r", encoding=FILE_ENCODING) as f:
                theme_data = json.load(f)
                display_name = theme_data.get('name', theme_name)
                description = theme_data.get('description', '')
        except (OSError, json.JSONDecodeError):
            display_name = theme_name
            description = ""
        print(f"  {theme_name}")
        print(f"    {display_name}")
        if description:
            print(f"    {description}")
        print()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="Generate beautiful map posters for any city",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  python create_map_poster.py --city "New York" --country "USA"
  python create_map_poster.py --city "New York" --country "USA" -l 40.776676 -73.971321 --theme neon_cyberpunk
  python create_map_poster.py --city Tokyo --country Japan --theme midnight_blue
  python create_map_poster.py --city Paris --country France --theme noir --distance 15000
  python create_map_poster.py --list-themes
        """,
    )

    parser.add_argument("--city", "-c", type=str, help="City name")
    parser.add_argument("--country", "-C", type=str, help="Country name")
    parser.add_argument(
        "--latitude",
        "-lat",
        dest="latitude",
        type=str,
        help="Override latitude center point",
    )
    parser.add_argument(
        "--longitude",
        "-long",
        dest="longitude",
        type=str,
        help="Override longitude center point",
    )
    parser.add_argument(
        "--country-label",
        dest="country_label",
        type=str,
        help="Override country text displayed on poster",
    )
    parser.add_argument(
        "--theme",
        "-t",
        type=str,
        default="terracotta",
        help="Theme name (default: terracotta)",
    )
    parser.add_argument(
        "--all-themes",
        "--All-themes",
        dest="all_themes",
        action="store_true",
        help="Generate posters for all themes",
    )
    parser.add_argument(
        "--distance",
        "-d",
        type=int,
        default=18000,
        help="Map radius in meters (default: 18000)",
    )
    parser.add_argument(
        "--width",
        "-W",
        type=float,
        default=12,
        help="Image width in inches (default: 12, max: 20 )",
    )
    parser.add_argument(
        "--height",
        "-H",
        type=float,
        default=16,
        help="Image height in inches (default: 16, max: 20)",
    )
    parser.add_argument(
        "--list-themes", action="store_true", help="List all available themes"
    )
    parser.add_argument(
        "--display-city",
        "-dc",
        type=str,
        help="Custom display name for city (for i18n support)",
    )
    parser.add_argument(
        "--display-country",
        "-dC",
        type=str,
        help="Custom display name for country (for i18n support)",
    )
    parser.add_argument(
        "--font-family",
        type=str,
        help='Google Fonts family name (e.g., "Noto Sans JP", "Open Sans"). If not specified, uses local Roboto fonts.',
    )
    parser.add_argument(
        "--format",
        "-f",
        default="png",
        choices=["png", "svg", "pdf"],
        help="Output format for the poster (default: png)",
    )
    parser.add_argument(
        "--preset",
        "-p",
        type=str,
        metavar="PRESET",
        help=f"Output size preset: {', '.join(sorted(PRESETS))}",
    )
    parser.add_argument(
        "--pixels",
        type=str,
        help="Exact pixel output, e.g. 1920x1080 (overrides --preset)",
    )
    parser.add_argument(
        "--dpi",
        type=int,
        default=DEFAULT_DPI,
        help=f"Output DPI (default: {DEFAULT_DPI})",
    )
    parser.add_argument(
        "--orientation",
        choices=["portrait", "landscape"],
        help="Force orientation (swaps preset/pixel dimensions if needed)",
    )
    parser.add_argument(
        "--network-type",
        dest="network_type",
        choices=["all", "drive", "bike", "walk"],
        default="all",
        help="OSM network type (drive is much faster for large cities)",
    )
    parser.add_argument(
        "--preview",
        action="store_true",
        help="Fast low-resolution draft (96 DPI, PNG only)",
    )
    parser.add_argument("--logo", type=str, help="Path to a logo image (PNG/JPEG)")
    parser.add_argument(
        "--logo-position",
        dest="logo_position",
        choices=list(LOGO_POSITIONS),
        default="above-title",
        help="Logo anchor position (default: above-title)",
    )
    parser.add_argument(
        "--logo-size",
        dest="logo_size",
        type=float,
        default=0.12,
        help="Logo width as fraction of poster width, 0-1 (default: 0.12)",
    )
    parser.add_argument(
        "--logo-opacity",
        dest="logo_opacity",
        type=float,
        default=1.0,
        help="Logo opacity 0..1 (default: 1.0)",
    )
    parser.add_argument(
        "--text-position",
        dest="text_position",
        choices=["bottom", "top", "none"],
        default="bottom",
        help="Text block position (none = wallpaper mode)",
    )
    parser.add_argument(
        "--no-fade",
        dest="fade_enabled",
        action="store_false",
        help="Draw no edge gradients (wallpaper mode never has them anyway)",
    )
    parser.add_argument(
        "--fade-height",
        dest="fade_height",
        type=float,
        default=100.0,
        metavar="PCT",
        help="Fade height as a percentage of standard, 25-200 (default: 100)",
    )
    parser.add_argument(
        "--fade-opacity",
        dest="fade_opacity",
        type=float,
        default=100.0,
        metavar="PCT",
        help="Fade strength as a percentage, 0-100 (default: 100)",
    )

    args = parser.parse_args()

    # If no arguments provided, show examples
    if len(sys.argv) == 1:
        print_examples()
        sys.exit(0)

    # List themes if requested
    if args.list_themes:
        list_themes()
        sys.exit(0)

    # Validate required arguments
    if not args.city or not args.country:
        print("Error: --city and --country are required.\n")
        print_examples()
        sys.exit(1)

    # Enforce maximum dimensions
    if args.width > 20:
        print(
            f"⚠ Width {args.width} exceeds the maximum allowed limit of 20. It's enforced as max limit 20."
        )
        args.width = 20.0
    if args.height > 20:
        print(
            f"⚠ Height {args.height} exceeds the maximum allowed limit of 20. It's enforced as max limit 20."
        )
        args.height = 20.0

    # Resolve output size and overlay options before any network access so
    # bad arguments fail fast with a friendly message.
    if args.dpi <= 0:
        print("Error: --dpi must be a positive integer.")
        sys.exit(1)

    try:
        size = resolve_size(
            preset=args.preset,
            pixels=args.pixels,
            width_in=args.width,
            height_in=args.height,
            dpi=args.dpi,
            orientation=args.orientation,
        )
    except ValueError as e:
        print(f"Error: {e}")
        sys.exit(1)

    px_width = round(size.width_in * size.dpi)
    px_height = round(size.height_in * size.dpi)
    if px_width > MAX_PIXELS_PER_SIDE or px_height > MAX_PIXELS_PER_SIDE:
        print(
            f"Error: {px_width}x{px_height} px at {args.dpi} DPI exceeds the maximum of "
            f"{MAX_PIXELS_PER_SIDE} px per side. Reduce --dpi, --width or --height."
        )
        sys.exit(1)

    logo = None
    if args.logo:
        if not os.path.isfile(args.logo):
            print(f"Error: logo file not found: {args.logo}")
            sys.exit(1)
        if not 0.0 < args.logo_size <= 1.0:
            print("Error: --logo-size must be greater than 0 and at most 1.")
            sys.exit(1)
        if not 0.0 <= args.logo_opacity <= 1.0:
            print("Error: --logo-opacity must be between 0 and 1.")
            sys.exit(1)
        logo = LogoSpec(
            path=args.logo,
            position=args.logo_position,
            size=args.logo_size,
            opacity=args.logo_opacity,
        )

    # Percentages on the command line, fractions in the pipeline: --fade-height
    # is a multiplier on layout._GRADIENT_EXTENT_IN and --fade-opacity a scale
    # on the ramp's alpha. Checked even without --no-fade, because both are
    # ignored by it rather than implied by it.
    if not 25.0 <= args.fade_height <= 200.0:
        print("Error: --fade-height must be between 25 and 200.")
        sys.exit(1)
    if not 0.0 <= args.fade_opacity <= 100.0:
        print("Error: --fade-opacity must be between 0 and 100.")
        sys.exit(1)

    preview = args.preview
    if preview and args.format != "png":
        print("⚠ --preview only applies to PNG output; ignoring.")
        preview = False

    available_themes = get_available_themes()
    if not available_themes:
        print("No themes found in 'themes/' directory.")
        sys.exit(1)

    if args.all_themes:
        themes_to_generate = available_themes
    else:
        if args.theme not in available_themes:
            print(f"Error: Theme '{args.theme}' not found.")
            print(f"Available themes: {', '.join(available_themes)}")
            sys.exit(1)
        themes_to_generate = [args.theme]

    print("=" * 50)
    print("City Map Poster Generator")
    print("=" * 50)

    # Load custom fonts if specified
    custom_fonts = None
    if args.font_family:
        custom_fonts = load_fonts(args.font_family)
        if not custom_fonts:
            print(f"⚠ Failed to load '{args.font_family}', falling back to Roboto")

    # Load and validate every theme up front: a broken theme file should not
    # surface only after geocoding and fetching the map data.
    try:
        loaded_themes = {name: load_theme(name) for name in themes_to_generate}
    except (ThemeError, json.JSONDecodeError) as e:
        print(f"Error: {e}")
        sys.exit(1)

    # Get coordinates and generate poster
    try:
        if args.latitude and args.longitude:
            lat = parse(args.latitude)
            lon = parse(args.longitude)
            coords = [lat, lon]
            print(f"✓ Coordinates: {', '.join([str(i) for i in coords])}")
        else:
            coords = get_coordinates(args.city, args.country)

        for theme_name in themes_to_generate:
            output_file = generate_output_filename(
                args.city, theme_name, args.format, preview=preview
            )
            create_poster(
                args.city,
                args.country,
                coords,
                args.distance,
                output_file,
                args.format,
                loaded_themes[theme_name],
                size,
                network_type=args.network_type,
                text_position=args.text_position,
                logo=logo,
                preview=preview,
                country_label=args.country_label,
                display_city=args.display_city,
                display_country=args.display_country,
                fonts=custom_fonts or FONTS,
                fade_enabled=args.fade_enabled,
                fade_height=args.fade_height / 100.0,
                fade_opacity=args.fade_opacity / 100.0,
            )

        print("\n" + "=" * 50)
        print("✓ Poster generation complete!")
        print("=" * 50)

    except Exception as e:
        print(f"\n✗ Error: {e}")
        import traceback

        traceback.print_exc()
        sys.exit(1)
