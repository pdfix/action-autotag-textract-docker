import argparse
import logging
import sys
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Optional

from autotag import AutotagUsingAmazonTextractRecognition
from constants import CONFIG_FILE
from create_template import CreateTemplateJsonUsingAmazonTextract
from exceptions import (
    EC_ARG_GENERAL,
    MESSAGE_ARG_GENERAL,
    MESSAGE_ARG_OUTPUT_NOT_JSON,
    MESSAGE_ARG_OUTPUT_NOT_PDF,
    ArgumentInputNotPdfException,
    ArgumentOutputExtensionException,
    ArgumentOutputFolderNotExistsException,
    ArgumentParamsException,
    ArgumentZoomException,
    ExpectedException,
)
from image_update import DockerImageContainerUpdateChecker
from logger import get_logger
from params_parser import ParamsParser

logger: logging.Logger = get_logger("app_logger")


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
            case "input":
                parser.add_argument("--input", "-i", type=str, required=True, help="The input PDF file.")
            case "key":
                parser.add_argument("--key", type=str, default="", nargs="?", help="PDFix license key.")
            case "name":
                parser.add_argument("--name", type=str, default="", nargs="?", help="PDFix license name.")
            case "output":
                parser.add_argument("--output", "-o", type=str, required=required_output, help=output_help)
            case "params":
                parser.add_argument(
                    "--params",
                    type=str,
                    required=True,
                    help="Path to JSON file with parameters: aws_id, aws_secret, aws_region and zoom.",
                )
            case "password":
                parser.add_argument(
                    "--password", type=str, default="", help="Password to open a password-protected PDF document."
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


def read_params(params_path: str) -> dict[str, Any]:
    """
    Read the params JSON file into a dictionary of param name and value.

    Args:
        params_path (str): Path to params JSON file.

    Returns:
        Param values by name.
    """
    params_parser = ParamsParser(params_path, [])
    params_parser.parse()
    return params_parser.params


def parse_aws(params: dict[str, Any]) -> tuple[str, str, str]:
    """
    Amazon credentials and region from params.

    Args:
        params (dict[str, Any]): Params from the params JSON file.

    Returns:
        AWS Access Key ID, AWS Secret Access Key and AWS region.
    """
    try:
        aws_id: str = str(params["aws_id"])
        aws_secret: str = str(params["aws_secret"])
        aws_region: str = str(params["aws_region"])
    except KeyError as e:
        raise ArgumentParamsException(f"Missing parameter {e}.")
    return aws_id, aws_secret, aws_region


def run_autotag_subcommand(args) -> None:
    params: dict[str, Any] = read_params(args.params)
    aws_id, aws_secret, aws_region = parse_aws(params)
    zoom: float = check_zoom(params)
    autotagging_pdf(aws_id, aws_secret, aws_region, args.name, args.key, args.input, args.output, zoom, args.password)


def check_output_file(output_path: str, extension: str, message: str) -> None:
    """
    Check the output file extension and that its folder exists before any processing.

    Args:
        output_path (str): Path to the output file.
        extension (str): Allowed lowercase extension, for example ".pdf".
        message (str): Error message when the extension is not allowed.
    """
    if Path(output_path).suffix.lower() != extension:
        raise ArgumentOutputExtensionException(message)
    output_folder: Path = Path(output_path).resolve().parent
    if not output_folder.is_dir():
        raise ArgumentOutputFolderNotExistsException(output_folder.as_posix())


def check_input_pdf(input_path: str) -> None:
    """
    Check that the input is an existing PDF file.

    Args:
        input_path (str): Path to the input PDF file.
    """
    path: Path = Path(input_path)
    if path.suffix.lower() != ".pdf" or not path.is_file():
        raise ArgumentInputNotPdfException(input_path)


def check_zoom(params: dict[str, Any]) -> float:
    """
    Zoom level for rendering pages from params.

    Args:
        params (dict[str, Any]): Params from the params JSON file.

    Returns:
        Zoom level from 1.0 to 4.0.
    """
    try:
        # PDFix Desktop writes the value as text ("2.0") or as number when the user changes it
        zoom: float = float(params["zoom"])
    except KeyError:
        raise ArgumentParamsException("Missing parameter 'zoom'.")
    except (TypeError, ValueError):
        raise ArgumentParamsException(f"Parameter 'zoom' must be a number, not '{params['zoom']}'.")
    if zoom < 1.0 or zoom > 4.0:
        raise ArgumentZoomException()
    return zoom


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
# @KA:param input_pdf
# @KA:desc PDF document to tag. It is only read, never changed. Password-protected PDFs are not
# supported.
# @KA:problem "Input file must be an existing PDF document." (error 13)
# @KA:solution The file shown in the message was not found or does not have the `.pdf`
# extension. Select an existing PDF file.
# @KA:problem "PDF document is password-protected. Remove the password with another action first." (error 34)
# @KA:solution The PDF needs a password to open. Remove the password with another action or in a PDF editor and run the
# action again. From the command line, pass the password with `--password`.
# @KA:param output_pdf
# @KA:desc Where the tagged PDF is saved. The folder must already exist; an existing file with
# the same name is overwritten. The folder is checked before any page is sent to Amazon Textract.
# @KA:problem "Output file must be PDF document." (error 11)
# @KA:solution Select an output file with the `.pdf` extension.
# @KA:problem "Output folder does not exist." (error 12)
# @KA:solution Create the folder shown in the message or select another output file.
# @KA:param aws_id
# @KA:desc AWS Access Key ID of an AWS account (user) that is allowed to use Amazon Textract.
# Required.
# @KA:problem "Amazon credentials problem. Please check the provided credentials." (error 31)
# @KA:solution The key ID or secret key is wrong, empty or disabled. Copy both keys again from
# your AWS account.
# @KA:param aws_secret
# @KA:desc AWS Secret Access Key that belongs to the **AWS Access Key ID**. Required.
# @KA:param aws_region
# @KA:desc AWS region where Amazon Textract is called (default `us-east-1`). Pick a region
# close to you or one required by your data policy.
# @KA:problem "Could not connect to the specified Amazon endpoint." (error 33)
# @KA:solution There is no internet connection or Amazon Textract is not available in the
# selected region. Check the connection or select another region.
# @KA:param zoom
# @KA:desc Zoom used to render each page into the image sent to Amazon Textract, from 1.0 to 4.0
# (default 2.0, about 144 DPI). Higher zoom helps with small text but makes processing slower.
# @KA:problem "Zoom level must be between 1.0 and 4.0." (error 14)
# @KA:solution Set **Rendering Zoom Level** to a value from 1.0 to 4.0.
# @KA:logic Pages are sent to Amazon Textract
# @KA:desc Every page is sent as an image to Amazon Textract (layout and table analysis) in the
# selected AWS region, one request per page, using your AWS keys. Pages leave your computer, an
# internet connection is needed, and AWS charges for every page. The text that Amazon Textract
# reads is used only to find regions on the page; the tags are created from the content of the
# PDF itself, so scanned pages without a text layer need OCR first.
# @KA:problem Amazon Textract processing failed. (error 30)
# @KA:solution The log line above the error shows the message from Amazon. Check that the
# region is selected and that Amazon Textract is enabled for your AWS account.
# @KA:logic Opening the PDF
# @KA:desc The PDF is opened before any page is sent to Amazon Textract, so problems with
# the input file cost nothing.
# @KA:problem "Failed to open PDF document." with "PDFix SDK error 30" (error 24)
# @KA:solution The input file is not a valid PDF. Open and save it again in a PDF editor and
# run the action again.
# @KA:logic Document without pages
# @KA:desc A PDF without pages is saved unchanged as the output file; nothing is sent to
# Amazon Textract.
# @KA:logic Saving the tagged PDF
# @KA:desc The tagged document is saved as the output file. The generated layout template
# is not saved; use **Create Layout Template JSON (Textract)** to get it.
# @KA:problem "Failed to save PDF document." (error 25)
# @KA:solution The output file cannot be written, for example it is open in another
# application or the folder is read-only. Close the file or select another output file.
# @KA:logic Existing tags are replaced
# @KA:desc The whole document is tagged from scratch: the old structure tree and all old tags
# and artifact marks are removed first, nothing of them is kept.
# @KA:problem "Failed to tag PDF document." (error 26)
# @KA:solution PDFix SDK could not tag the document with the detected layout. Try
# **Create Layout Template JSON (Textract)**, check the template in the template editor and
# tag with **AutoTag (PDFix)**.
# @KA:logic What is not done
# @KA:desc The action only creates tags. It does not run OCR, add a description of images,
# create heading levels, set the document title or language, or fix metadata, and it does not
# validate the result. Run the matching actions afterwards and check the result with a PDF/UA
# validation.
# @KA:logic Page rendering
# @KA:desc Each page is rendered into a JPG image with the selected **Rendering Zoom Level**.
# @KA:problem "Failed to render PDF page into image." (error 23)
# @KA:solution The page cannot be drawn by PDFix SDK. Open and save the PDF again in a PDF editor
# and run the action again.
# @KA:logic How detected regions become tags
# @KA:desc Regions found by Amazon Textract are converted to the layout template like this:
# **Title** becomes `Title`; every **section header** becomes heading `H1` (Amazon Textract
# gives no heading levels); **text** becomes `P`, or `Caption` when Amazon Textract marks it
# as a table title; **lists** become `L` with one `LI` per item (bullets and numbers are not
# detected separately); **tables** keep rows, columns, merged cells and column header cells;
# **figures** become `Figure` with alternate text taken from the text Amazon Textract read
# inside the image (no description of the image); **headers**, **footers** and **page
# numbers** become artifacts, a footer that Amazon Textract marks as a table footnote becomes
# `Note`. Other regions become `P`. When regions overlap by more than half, only the one with
# the highest confidence is used. Reading order follows Amazon Textract.
# @KA:logic Template comments
# @KA:desc Each region in the template has a comment with its type and confidence (for
# example "table 99%"); handwritten text is noted as "is handwritten". You can see them in
# the template editor.
# @KA:logic PDFix license
# @KA:desc PDFix Desktop passes your PDFix license to the action automatically. Without a
# license the action runs in trial mode.
# @KA:problem The output PDF has watermarks or randomly redacted content.
# @KA:solution Trial mode is active. Activate your PDFix license in PDFix Desktop and run the
# action again.
# @KA:problem "Failed to authorize PDFix SDK account." (error 22) or activation failed (error 21)
# @KA:solution The PDFix license is not valid. Check the license in PDFix Desktop.
def autotagging_pdf(
    aws_access_key_id: str,
    aws_secret_access_key: str,
    aws_region: str,
    license_name: Optional[str],
    license_key: Optional[str],
    input_path: str,
    output_path: str,
    zoom: float,
    password: str = "",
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
        password (str): Password of the PDF document, empty when it has none.
    """
    # Check order as in other actions: output extension, output folder, input, then license (params before)
    check_output_file(output_path, ".pdf", MESSAGE_ARG_OUTPUT_NOT_PDF)
    check_input_pdf(input_path)

    autotag = AutotagUsingAmazonTextractRecognition(
        aws_access_key_id,
        aws_secret_access_key,
        aws_region,
        license_name,
        license_key,
        input_path,
        output_path,
        zoom,
        password,
    )
    autotag.process_file()


def run_template_subcommand(args) -> None:
    params: dict[str, Any] = read_params(args.params)
    aws_id, aws_secret, aws_region = parse_aws(params)
    zoom: float = check_zoom(params)
    create_template_json(
        aws_id, aws_secret, aws_region, args.name, args.key, args.input, args.output, zoom, args.password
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
# @KA:param input_pdf
# @KA:desc PDF document to analyze. It is only read, never changed. Password-protected PDFs are
# not supported.
# @KA:problem "Input file must be an existing PDF document." (error 13)
# @KA:solution The file shown in the message was not found or does not have the `.pdf`
# extension. Select an existing PDF file.
# @KA:problem "PDF document is password-protected. Remove the password with another action first." (error 34)
# @KA:solution The PDF needs a password to open. Remove the password with another action or in a PDF editor and run the
# action again. From the command line, pass the password with `--password`.
# @KA:param output_json
# @KA:desc Where the layout template is saved. The folder must already exist; an existing file
# with the same name is overwritten. The folder is checked before any page is sent to Amazon
# Textract.
# @KA:problem "Output file must be JSON file." (error 11)
# @KA:solution Select an output file with the `.json` extension.
# @KA:problem "Output folder does not exist." (error 12)
# @KA:solution Create the folder shown in the message or select another output file.
# @KA:param aws_id
# @KA:desc AWS Access Key ID of an AWS account (user) that is allowed to use Amazon Textract.
# Required.
# @KA:problem "Amazon credentials problem. Please check the provided credentials." (error 31)
# @KA:solution The key ID or secret key is wrong, empty or disabled. Copy both keys again from
# your AWS account.
# @KA:param aws_secret
# @KA:desc AWS Secret Access Key that belongs to the **AWS Access Key ID**. Required.
# @KA:param aws_region
# @KA:desc AWS region where Amazon Textract is called (default `us-east-1`). Pick a region
# close to you or one required by your data policy.
# @KA:problem "Could not connect to the specified Amazon endpoint." (error 33)
# @KA:solution There is no internet connection or Amazon Textract is not available in the
# selected region. Check the connection or select another region.
# @KA:param zoom
# @KA:desc Zoom used to render each page into the image sent to Amazon Textract, from 1.0 to 4.0
# (default 2.0, about 144 DPI). Higher zoom helps with small text but makes processing slower.
# @KA:problem "Zoom level must be between 1.0 and 4.0." (error 14)
# @KA:solution Set **Rendering Zoom Level** to a value from 1.0 to 4.0.
# @KA:logic Pages are sent to Amazon Textract
# @KA:desc Every page is sent as an image to Amazon Textract (layout and table analysis) in the
# selected AWS region, one request per page, using your AWS keys. Pages leave your computer, an
# internet connection is needed, and AWS charges for every page. The text that Amazon Textract
# reads is used only to find regions on the page; the tags are created from the content of the
# PDF itself, so scanned pages without a text layer need OCR first.
# @KA:problem Amazon Textract processing failed. (error 30)
# @KA:solution The log line above the error shows the message from Amazon. Check that the
# region is selected and that Amazon Textract is enabled for your AWS account.
# @KA:logic Opening the PDF
# @KA:desc The PDF is opened before any page is sent to Amazon Textract, so problems with
# the input file cost nothing.
# @KA:problem "Failed to open PDF document." with "PDFix SDK error 30" (error 24)
# @KA:solution The input file is not a valid PDF. Open and save it again in a PDF editor and
# run the action again.
# @KA:logic Document without pages
# @KA:desc A PDF without pages gets a template without page regions; nothing is sent to
# Amazon Textract.
# @KA:logic Saving the template
# @KA:desc The template is saved as JSON. It contains one block of regions per page and the
# PDFix SDK version used, and it can be opened in the PDFix Desktop template editor.
# @KA:logic Page rendering
# @KA:desc Each page is rendered into a JPG image with the selected **Rendering Zoom Level**.
# @KA:problem "Failed to render PDF page into image." (error 23)
# @KA:solution The page cannot be drawn by PDFix SDK. Open and save the PDF again in a PDF editor
# and run the action again.
# @KA:logic How detected regions become tags
# @KA:desc Regions found by Amazon Textract are converted to the layout template like this:
# **Title** becomes `Title`; every **section header** becomes heading `H1` (Amazon Textract
# gives no heading levels); **text** becomes `P`, or `Caption` when Amazon Textract marks it
# as a table title; **lists** become `L` with one `LI` per item (bullets and numbers are not
# detected separately); **tables** keep rows, columns, merged cells and column header cells;
# **figures** become `Figure` with alternate text taken from the text Amazon Textract read
# inside the image (no description of the image); **headers**, **footers** and **page
# numbers** become artifacts, a footer that Amazon Textract marks as a table footnote becomes
# `Note`. Other regions become `P`. When regions overlap by more than half, only the one with
# the highest confidence is used. Reading order follows Amazon Textract.
# @KA:logic Template comments
# @KA:desc Each region in the template has a comment with its type and confidence (for
# example "table 99%"); handwritten text is noted as "is handwritten". You can see them in
# the template editor.
# @KA:logic PDFix license
# @KA:desc PDFix Desktop passes your PDFix license to the action automatically. Without a
# license the action runs in trial mode. Trial mode adds watermarks only to saved PDFs, so the
# page images sent to Amazon Textract and the template are the same as with a license.
# @KA:problem "Failed to authorize PDFix SDK account." (error 22) or activation failed (error 21)
# @KA:solution The PDFix license is not valid. Check the license in PDFix Desktop.
def create_template_json(
    aws_access_key_id: str,
    aws_secret_access_key: str,
    aws_region: str,
    license_name: Optional[str],
    license_key: Optional[str],
    input_path: str,
    output_path: str,
    zoom: float,
    password: str = "",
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
        password (str): Password of the PDF document, empty when it has none.
    """
    # Check order as in other actions: output extension, output folder, input, then license (params before)
    check_output_file(output_path, ".json", MESSAGE_ARG_OUTPUT_NOT_JSON)
    check_input_pdf(input_path)

    template_creator = CreateTemplateJsonUsingAmazonTextract(
        aws_access_key_id,
        aws_secret_access_key,
        aws_region,
        license_name,
        license_key,
        input_path,
        output_path,
        zoom,
        password,
    )
    template_creator.process_file()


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
        ["name", "key", "input", "output", "password", "params"],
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
        ["name", "key", "input", "output", "password", "params"],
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
