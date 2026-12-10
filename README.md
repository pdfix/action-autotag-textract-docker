# PDF Accessibility Amazon Textract

A Docker image that automatically tags a PDF or creates a layout template JSON using Amazon Textract.

## Table of Contents

- [PDF Accessibility Amazon Textract](#pdf-accessibility-amazon-textract)
  - [Getting started](#getting-started)
  - [Usage](#usage)
  - [Commands](#commands)
  - [Arguments](#arguments)
    - [Params JSON](#params-json)
  - [How it works](#how-it-works)
  - [Exit codes](#exit-codes)
  - [Examples](#examples)
  - [Help \& support](#help--support)
  - [Licenses](#licenses)

## Getting started

You need Docker installed. The first run downloads the image and may take longer than later runs.

## Usage

Mount a folder into the container and run a subcommand:

```bash
docker run --rm -v "$(pwd)":/data -w /data pdfix/autotag-textract:latest <command> [options]
```

## Commands

- `tag`: Tag a PDF using Amazon Textract layout recognition
- `template`: Create a layout template JSON for later tagging

## Arguments

### Common (used by `tag` and `template`)

| Option | Required | Type / expected value | Description |
|---|:---:|---|---|
| `--params` | yes | Path to a `.json` file | AWS keys, region and zoom (see [Params JSON](#params-json)) |
| `--name` | no | String (PDFix account license name) | PDFix license name |
| `--key` | no | String (PDFix account license key) | PDFix license key |

### `tag`

| Option | Required | Type / expected value | Description |
|---|:---:|---|---|
| `--input`, `-i` | yes | Path to an existing `.pdf` file | Input PDF |
| `--output`, `-o` | yes | Path for the output `.pdf` file | Output PDF |
| `--password` | no | String (default: empty) | Password to open a password-protected PDF |

### `template`

| Option | Required | Type / expected value | Description |
|---|:---:|---|---|
| `--input`, `-i` | yes | Path to an existing `.pdf` file | Input PDF |
| `--output`, `-o` | yes | Path ending in `.json` | Output JSON layout template |
| `--password` | no | String (default: empty) | Password to open a password-protected PDF |

### Params JSON

`--params` is a JSON array of parameter objects with at least `name` and `value`, as PDFix Desktop writes it:

| Name | Required | Value | Description |
|---|:---:|---|---|
| `aws_id` | yes | String | AWS Access Key ID |
| `aws_secret` | yes | String | AWS Secret Access Key |
| `aws_region` | yes | String (AWS region code, e.g. `us-east-1`) | AWS region |
| `zoom` | yes | Number or text, range **1.0–4.0** (Desktop default **2.0**) | Page render zoom |

```json
[
    {"name": "aws_id", "value": "<AWS Access Key ID>"},
    {"name": "aws_secret", "value": "<AWS Secret Access Key>"},
    {"name": "aws_region", "value": "us-east-1"},
    {"name": "zoom", "value": "2.0"}
]
```

## How it works

- Every page is rendered at `zoom` and sent to Amazon Textract (layout and tables, one paid request per page) with your AWS keys; the regions are converted into a PDFix layout template.
- `tag` removes the existing tags and tags the PDF from that template; `template` saves the template JSON (without a PDFix license on purpose, trial mode does not change the template).
- Section headers become `H1` (Textract gives no levels), table header cells `TH`, figures with text get it as alternate text.
- **Checks before processing:** params file and values (15), zoom (14), output extension (11) and folder (12), input (13), then the PDFix license and opening the PDF (password 34), all before any page is sent to Amazon.

## Exit codes

| Code | Meaning |
|---|---|
| 0 | Success |
| 1 | Unexpected error (`Failed to run the program:` + traceback) |
| 10 | Failed to parse arguments. Please check the usage and try again |
| 11 | Output file must be PDF document / Output file must be JSON file |
| 12 | Output folder does not exist |
| 13 | Input file must be an existing PDF document |
| 14 | Zoom level must be between 1.0 and 4.0 |
| 15 | Missing or invalid parameters |
| 20 | Failed to initialize PDFix SDK |
| 21 | Failed to activate PDFix SDK account |
| 22 | Failed to authorize PDFix SDK account |
| 23 | Failed to render PDF page into image |
| 24 | Failed to open PDF document |
| 25 | Failed to save PDF document |
| 26 | Failed to tag PDF document |
| 27 | Failed to create template JSON |
| 30 | Amazon Textract processing failed |
| 31 | Amazon credentials problem. Please check the provided credentials |
| 32 | Amazon region problem. Please check the provided region |
| 33 | Could not connect to the specified Amazon endpoint |
| 34 | PDF document is password-protected. Remove the password with another action first |

## Examples

Both examples read the AWS keys from `params.json` in the mounted folder (see [Params JSON](#params-json)).

Tag a PDF:

```bash
docker run --rm -v "$(pwd)":/data -w /data pdfix/autotag-textract:latest \
  tag --params /data/params.json \
  --name "${LICENSE_NAME}" --key "${LICENSE_KEY}" \
  -i /data/input.pdf -o /data/output.pdf
```

Create a layout template JSON:

```bash
docker run --rm -v "$(pwd)":/data -w /data pdfix/autotag-textract:latest \
  template --params /data/params.json \
  -i /data/document.pdf -o /data/template.json
```

## Help & support

For PDFix SDK licensing or issues, contact `support@pdfix.net`.

## Licenses

- [PDFix Terms](https://pdfix.net/terms)
- [Amazon Textract Textractor](https://github.com/aws-samples/amazon-textract-textractor) — [Apache 2.0](https://github.com/aws-samples/amazon-textract-textractor/blob/master/LICENSE)

Trial versions of the PDFix SDK may apply watermarks and redact random content in the output PDF.

