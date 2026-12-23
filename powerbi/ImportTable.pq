// Create a Text parameter named ExportFolder, then paste this in a blank query named ImportTable.
(TableName as text) as table =>
let
    Base = Text.TrimEnd(ExportFolder, {"\", "/"}) & "\",
    Manifest = Json.Document(File.Contents(Base & "manifest.json")),
    Spec = if Manifest[desktop_import_ready] <> true then
        error "Whole Number capacity check failed. Keep these CSVs as exact audit exports. See manifest.json."
        else Record.Field(Manifest[tables], TableName),
    Source = Csv.Document(File.Contents(Base & Spec[file]),
        [Delimiter = ",", Encoding = 65001, QuoteStyle = QuoteStyle.Csv]),
    Headers = Table.PromoteHeaders(Source, [PromoteAllScalars = true]),
    Expected = List.Transform(Spec[columns], each _[name]),
    Checked = if Table.ColumnNames(Headers) <> Expected then error "CSV header differs from manifest." else Headers,
    IsBlank = (value as nullable text) as logical => value = null or value = "",
    // Parse at most nine digits per chunk and assemble in decimal precision to avoid a binary-double text parse.
    ExactWhole = (value as nullable text) as nullable number =>
        if IsBlank(value) then null else
        let
            Negative = Text.StartsWith(value, "-"),
            Digits = if Negative then Text.Range(value, 1) else value,
            Characters = {"0", "1", "2", "3", "4", "5", "6", "7", "8", "9"},
            Chunks = if Digits = "" or Text.Select(Digits, Characters) <> Digits then
                error "Expected an exact signed integer in CSV." else List.Split(Text.ToList(Digits), 9),
            Magnitude = List.Accumulate(Chunks, 0, (previous, chunk) =>
                Value.Add(Value.Multiply(previous, Number.Power(10, List.Count(chunk)), Precision.Decimal),
                    Number.FromText(Text.Combine(chunk), "en-US"), Precision.Decimal)),
            Exact = if Negative then Value.Subtract(0, Magnitude, Precision.Decimal) else Magnitude,
            Whole = Int64.From(Exact)
        in
            if Value.Subtract(Whole, Exact, Precision.Decimal) <> 0 then
                error "Whole Number conversion lost precision." else Whole,
    Transform = (column as record) as list =>
        let
            Name = column[name],
            Kind = column[power_bi_type]
        in
            if Kind = "Whole Number" then {Name, ExactWhole, Int64.Type}
            else if Kind = "Date" then {Name, each if IsBlank(_) then null else
                Date.FromText(_, [Format = "yyyy-MM-dd", Culture = "en-US"]), type date}
            else if Kind = "Date/Time" then {Name, each if IsBlank(_) then null else
                DateTime.FromText(_, [Culture = "en-US"]), type datetime}
            else if Kind = "Decimal Number" then {Name, each if IsBlank(_) then null else
                Number.FromText(_, "en-US"), type number}
            else if Kind = "Text" then {Name, each _, type text}
            else error "Unknown Power BI type in manifest.",
    Typed = Table.TransformColumns(Checked, List.Transform(Spec[columns], Transform))
in
    Typed
