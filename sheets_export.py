"""
Writes the scraped rows to a Google Sheet using gspread and a service account.

Two ways to use it:
  1. Create a blank Google Sheet yourself, share it with the service account
     email as Editor, and put its ID in SPREADSHEET_ID in the .env file.
  2. Leave SPREADSHEET_ID empty and the script tries to create a new sheet.
     Some Google accounts do not allow this, so option 1 is safer.

After writing, the sheet is shared as "anyone with the link can view".
"""
import gspread


def export_to_sheet(rows, fields, credentials_file, spreadsheet_id=None,
                    title="SearchIQS Land Records"):
    """Write the rows to the sheet, make it public to read, return its URL."""
    client = gspread.service_account(filename=credentials_file)

    if spreadsheet_id:
        sheet = client.open_by_key(spreadsheet_id)
    else:
        sheet = client.create(title)

    worksheet = sheet.sheet1
    worksheet.clear()

    # First row is the header, then one row per record.
    values = [fields] + [[row.get(f, "") for f in fields] for row in rows]
    worksheet.update(range_name="A1", values=values)
    worksheet.freeze(rows=1)

    # Anyone with the link can view.
    sheet.share(None, perm_type="anyone", role="reader")
    return sheet.url