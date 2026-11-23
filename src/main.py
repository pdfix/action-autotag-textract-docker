import argparse
import logging
import sys
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Optional

from autotag import AutotagUsingAmazonTextractRecognition
from constants import CONFIG_FILE
from create_template import CreateTemplateJsonUsingAmazonTextract
from exceptions import (
    EC_ARG_GENERAL,
    MESSAGE_ARG_GENERAL,
    ArgumentInputPdfOutputJsonException,
    ArgumentInputPdfOutputPdfException,
    ArgumentOutputFolderNotExistsException,
    ArgumentZoomException,
    ExpectedException,
)
from image_update import DockerImageContainerUpdateChecker
from logger import get_logger

logger: logging.Logger = get_logger(__name__)


def set_arguments(
    parser: argparse.ArgumentParser, names: list, required_output: bool = True, output_help: str = ""
) -> None:
    """
    Set arguments for the parser based on the provided names and options.

    Args:
        parser (argparse.ArgumentParser): The argument parser to set arguments for.
        names (list): List of argument names to set.
        required_output (bool): Whether the output argument is required. Defaults to True.
        output_help (str): Help for output argument. Defaults to "".
    """
    for name in names:
        match name:
            case "aws-id":
                parser.add_argument("--aws_id", type=str, required=True, help="AWS Access Key ID.")
            case "aws-secret":
                parser.add_argument("--aws_secret", type=str, required=True, help="AWS Secret Access Key.")
            case "aws-region":
                parser.add_argument("--aws_region", type=str, required=True, help="AWS Region.")
            case "input":
                parser.add_argument("--input", "-i", type=str, required=True, help="The input PDF file.")
            case "key":
                parser.add_argument("--key", type=str, default="", nargs="?", help="PDFix license key.")
            case "name":
                parser.add_argument("--name", type=str, default="", nargs="?", help="PDFix license name.")
            case "output":
                parser.add_argument("--output", "-o", type=str, required=required_output, help=output_help)
            case "zoom":
                parser.add_argument(
                    "--zoom", type=float, default=2.0, help="Zoom level for the PDF page rendering (default: 2.0)."
                )


def run_config_subcommand(args) -> None:
    get_pdfix_config(args.output)


def get_pdfix_config(path: str) -> None:
    """
    If Path is not provided, output content of config.
    If Path is provided, copy config to destination path.

    Args:
        path (string): Destination path for config.json file
    """
    config_path: Path = Path(__file__).parent.parent.joinpath(CONFIG_FILE)

    with open(config_path, "r", encoding="utf-8") as file:
        if path is None:
            print(file.read())
        else:
            with open(path, "w") as out:
                out.write(file.read())


def run_autotag_subcommand(args) -> None:
    autotagging_pdf(
        args.aws_id, args.aws_secret, args.aws_region, args.name, args.key, args.input, args.output, args.zoom
    )


# @KA:action pdfix_autotag_textract
# @KA:desc Automatically tags the whole PDF using layout recognition by Amazon Textract. Every page
# is rendered as an image and sent to Amazon Textract, which finds titles, headings, paragraphs,
# lists, tables, figures, headers and footers. From these regions a PDFix layout template is created
# and the document is tagged with it. Existing tags are removed; the input file is not changed, the
# tagged PDF is saved as the output file.
# @KA:context Run on the **whole document** when a PDF is untagged or its tags should be replaced,
# especially for documents with tables. Needs your own AWS account with Amazon Textract and an
# internet connection; page images leave your computer and AWS charges for every page. Use
# **Create Layout Template JSON (Textract)** instead when you want to check or edit the detected
# layout before tagging.
def autotagging_pdf(
    aws_access_key_id: str,
    aws_secret_access_key: str,
    aws_region: str,
    license_name: Optional[str],
    license_key: Optional[str],
    input_path: str,
    output_path: str,
    zoom: float,
) -> None:
    """
    Autotagging PDF document with provided arguments

    Args:
        aws_access_key_id (str): AWS Access Key ID.
        aws_secret_access_key (str): AWS Secret Access Key.
        aws_region (str): AWS Region.
        license_name (Optional[str]): Name used in authorization in PDFix-SDK.
        license_key (Optional[str]): Key used in authorization in PDFix-SDK.
        input_path (str): Path to PDF document.
        output_path (str): Path to PDF document.
        zoom (float): Zoom level for rendering the page.
    """
    # @KA:param zoom
    # @KA:desc Zoom used to render each page into the image sent to Amazon Textract, from 1.0 to 4.0
    # (default 2.0, about 144 DPI). Higher zoom helps with small text but makes processing slower.
    # @KA:problem "Zoom level must be between 1.0 and 4.0." (error 11)
    # @KA:solution Set **Rendering Zoom Level** to a value from 1.0 to 4.0.
    if zoom < 1.0 or zoom > 4.0:
        raise ArgumentZoomException()

    # @KA:param input_pdf
    # @KA:desc PDF document to tag. It is only read, never changed. Password-protected PDFs are not
    # supported.
    # @KA:problem "Input and output file must be PDF documents." (error 13)
    # @KA:solution Use files with the `.pdf` extension for both input and output.
    #
    # @KA:param output_pdf
    # @KA:desc Where the tagged PDF is saved. The folder must already exist; an existing file with
    # the same name is overwritten. The folder is checked before any page is sent to Amazon Textract.
    # @KA:problem "Output folder does not exist." (error 14)
    # @KA:solution Create the folder shown in the message or select another output file.
    if input_path.lower().endswith(".pdf") and output_path.lower().endswith(".pdf"):
        output_folder: Path = Path(output_path).resolve().parent
        if not output_folder.is_dir():
            raise ArgumentOutputFolderNotExistsException(output_folder.as_posix())

        autotag = AutotagUsingAmazonTextractRecognition(
            aws_access_key_id,
            aws_secret_access_key,
            aws_region,
            license_name,
            license_key,
            input_path,
            output_path,
            zoom,
        )
        autotag.process_file()
    else:
        raise ArgumentInputPdfOutputPdfException()


def run_template_subcommand(args) -> None:
    create_template_json(
        args.aws_id, args.aws_secret, args.aws_region, args.name, args.key, args.input, args.output, args.zoom
    )


# @KA:action pdfix_create_layout_template_json_textract
# @KA:desc Creates a PDFix layout template (JSON) for the PDF using layout recognition by Amazon
# Textract. Every page is rendered as an image and sent to Amazon Textract, which finds titles,
# headings, paragraphs, lists, tables, figures, headers and footers; the regions of every page are
# saved in the template. The PDF is not changed and not tagged.
# @KA:context Run on the **whole document** when you want to review or correct the detected layout
# in the PDFix Desktop template editor before tagging, or reuse it for similar documents. The
# template remembers the PDFix SDK version it was made with, so **AutoTag (PDFix)** tags with the
# same version later. Needs your own AWS account with Amazon Textract and an internet connection;
# page images leave your computer and AWS charges for every page.
def create_template_json(
    aws_access_key_id: str,
    aws_secret_access_key: str,
    aws_region: str,
    license_name: Optional[str],
    license_key: Optional[str],
    input_path: str,
    output_path: str,
    zoom: float,
) -> None:
    """
    Creating template json for PDF document using provided arguments

    Args:
        aws_access_key_id (str): AWS Access Key ID.
        aws_secret_access_key (str): AWS Secret Access Key.
        aws_region (str): AWS Region.
        license_name (Optional[str]): Name used in authorization in PDFix-SDK.
        license_key (Optional[str]): Key used in authorization in PDFix-SDK.
        input_path (str): Path to PDF document.
        output_path (str): Path to JSON file.
        zoom (float): Zoom level for rendering the page.
    """
    # @KA:param zoom
    # @KA:desc Zoom used to render each page into the image sent to Amazon Textract, from 1.0 to 4.0
    # (default 2.0, about 144 DPI). Higher zoom helps with small text but makes processing slower.
    # @KA:problem "Zoom level must be between 1.0 and 4.0." (error 11)
    # @KA:solution Set **Rendering Zoom Level** to a value from 1.0 to 4.0.
    if zoom < 1.0 or zoom > 4.0:
        raise ArgumentZoomException()

    # @KA:param input_pdf
    # @KA:desc PDF document to analyze. It is only read, never changed. Password-protected PDFs are
    # not supported.
    # @KA:problem "Input file must be PDF document and output file must be JSON." (error 12)
    # @KA:solution Use a `.pdf` input file and a `.json` output file.
    #
    # @KA:param output_json
    # @KA:desc Where the layout template is saved. The folder must already exist; an existing file
    # with the same name is overwritten. The folder is checked before any page is sent to Amazon
    # Textract.
    # @KA:problem "Output folder does not exist." (error 14)
    # @KA:solution Create the folder shown in the message or select another output file.
    if input_path.lower().endswith(".pdf") and output_path.lower().endswith(".json"):
        output_folder: Path = Path(output_path).resolve().parent
        if not output_folder.is_dir():
            raise ArgumentOutputFolderNotExistsException(output_folder.as_posix())

        template_creator = CreateTemplateJsonUsingAmazonTextract(
            aws_access_key_id,
            aws_secret_access_key,
            aws_region,
            license_name,
            license_key,
            input_path,
            output_path,
            zoom,
        )
        template_creator.process_file()
    else:
        raise ArgumentInputPdfOutputJsonException()


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Autotag PDF file using layout recognition",
    )

    subparsers = parser.add_subparsers(title="Commands", dest="command", required=True)

    # Config subparser
    config_subparser = subparsers.add_parser(
        "config",
        help="Extract config file for integration",
    )
    set_arguments(
        config_subparser,
        ["output"],
        False,
        "Output to save the config JSON file. Application output is used if not provided.",
    )
    config_subparser.set_defaults(func=run_config_subcommand)

    # Autotag subparser
    autotag_subparser = subparsers.add_parser(
        "tag",
        help="Run autotag PDF document",
    )
    set_arguments(
        autotag_subparser,
        ["aws-id", "aws-secret", "aws-region", "name", "key", "input", "output", "zoom"],
        True,
        "The output PDF file.",
    )
    autotag_subparser.set_defaults(func=run_autotag_subcommand)

    # Template subparser
    template_subparser = subparsers.add_parser(
        "template",
        help="Create layout template JSON.",
    )
    set_arguments(
        template_subparser,
        ["aws-id", "aws-secret", "aws-region", "name", "key", "input", "output", "zoom"],
        True,
        "The output JSON file.",
    )
    template_subparser.set_defaults(func=run_template_subcommand)

    # Parse arguments
    try:
        args = parser.parse_args()
    except ExpectedException as e:
        logger.error(e.message)
        sys.exit(e.error_code)
    except SystemExit as e:
        if e.code != 0:
            logger.error(MESSAGE_ARG_GENERAL)
            sys.exit(EC_ARG_GENERAL)
        # This happens when --help is used, exit gracefully
        sys.exit(0)
    except Exception as e:
        logger.error("Failed to run the program:")
        logger.exception(e)
        sys.exit(1)

    if hasattr(args, "func"):
        # Check for updates only when help is not checked
        update_checker = DockerImageContainerUpdateChecker()
        # Check it in separate thread not to be delayed when there is slow or no internet connection
        update_thread = threading.Thread(target=update_checker.check_for_image_updates)
        update_thread.start()

        # Measure the time it takes to make all requests
        start_time = time.time()  # Record the start time
        current_time = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
        logger.info(f"Processing started at: {current_time}")

        # Run subcommand
        try:
            args.func(args)
        except ExpectedException as e:
            logger.error(e.message)
            if e.sdk_error:
                logger.error(e.sdk_error)
            sys.exit(e.error_code)
        except Exception as e:
            # not expected exception -> print stack trace and what exception happened
            logger.error("Failed to run the program:")
            logger.exception(e)
            sys.exit(1)
        finally:
            end_time = time.time()  # Record the end time
            elapsed_time = end_time - start_time  # Calculate the elapsed time
            current_time = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
            logger.info(f"Processing finished at: {current_time}. Elapsed time: {elapsed_time:.2f} seconds")

            # Make sure to let update thread finish before exiting
            update_thread.join()
    else:
        parser.print_help()


if __name__ == "__main__":
    main()
