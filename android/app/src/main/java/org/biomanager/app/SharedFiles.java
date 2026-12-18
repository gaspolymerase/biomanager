package org.biomanager.app;

import android.content.ContentProvider;
import android.content.ContentValues;
import android.content.Context;
import android.database.Cursor;
import android.database.MatrixCursor;
import android.net.Uri;
import android.os.ParcelFileDescriptor;
import android.provider.OpenableColumns;

import java.io.File;
import java.io.FileNotFoundException;
import java.io.IOException;
import java.util.Locale;

/**
 * The files the offline screens export (sheets, a backup), for the app its
 * person picks in the share sheet: content://org.biomanager.app.files/export/NAME,
 * read only, and only by an app the share hands them to (not exported; the
 * share grants each read). They live in the app's cache (cache/export), and
 * the next export replaces them. A small FileProvider of its own, so the app
 * needs no AndroidX library for it.
 */
public class SharedFiles extends ContentProvider {
    static final String FOLDER = "export";

    static String authority(Context context) {
        return context.getPackageName() + ".files";
    }

    /** Where the files to share are written (emptied by each export). */
    static File folder(Context context) {
        return new File(context.getCacheDir(), FOLDER);
    }

    static Uri uri(Context context, File file) {
        return new Uri.Builder().scheme("content").authority(authority(context))
                .appendPath(FOLDER).appendPath(file.getName()).build();
    }

    static String type(String name) {
        String lower = name.toLowerCase(Locale.ROOT);
        if (lower.endsWith(".csv")) return "text/csv";
        if (lower.endsWith(".json")) return "application/json";
        if (lower.endsWith(".html") || lower.endsWith(".htm")) return "text/html";
        if (lower.endsWith(".txt")) return "text/plain";
        return "application/octet-stream";
    }

    /** The file a link names: only a file directly in the export folder. */
    private File file(Uri uri) throws FileNotFoundException {
        Context context = getContext();
        if (context == null || uri.getPathSegments().size() != 2 || !FOLDER.equals(uri.getPathSegments().get(0))) {
            throw new FileNotFoundException(String.valueOf(uri));
        }
        File dir = folder(context);
        File file = new File(dir, uri.getPathSegments().get(1));
        try {
            if (!file.getCanonicalFile().getParentFile().equals(dir.getCanonicalFile()) || !file.isFile()) {
                throw new FileNotFoundException(String.valueOf(uri));
            }
        } catch (IOException e) {
            throw new FileNotFoundException(String.valueOf(uri));
        }
        return file;
    }

    @Override
    public boolean onCreate() {
        return true;
    }

    @Override
    public ParcelFileDescriptor openFile(Uri uri, String mode) throws FileNotFoundException {
        if (mode != null && !"r".equals(mode)) throw new SecurityException("read only");
        return ParcelFileDescriptor.open(file(uri), ParcelFileDescriptor.MODE_READ_ONLY);
    }

    @Override
    public Cursor query(Uri uri, String[] projection, String selection, String[] selectionArgs, String sortOrder) {
        File file;
        try {
            file = file(uri);
        } catch (FileNotFoundException e) {
            return null;
        }
        String[] columns = projection != null ? projection
                : new String[] {OpenableColumns.DISPLAY_NAME, OpenableColumns.SIZE};
        int n = 0;
        String[] kept = new String[columns.length];
        Object[] values = new Object[columns.length];
        for (String column : columns) {
            if (OpenableColumns.DISPLAY_NAME.equals(column)) {
                kept[n] = column;
                values[n++] = file.getName();
            } else if (OpenableColumns.SIZE.equals(column)) {
                kept[n] = column;
                values[n++] = file.length();
            }
        }
        String[] outColumns = new String[n];
        Object[] outValues = new Object[n];
        System.arraycopy(kept, 0, outColumns, 0, n);
        System.arraycopy(values, 0, outValues, 0, n);
        MatrixCursor cursor = new MatrixCursor(outColumns, 1);
        cursor.addRow(outValues);
        return cursor;
    }

    @Override
    public String getType(Uri uri) {
        String name = uri.getLastPathSegment();
        return name == null ? null : type(name);
    }

    @Override
    public Uri insert(Uri uri, ContentValues values) {
        throw new UnsupportedOperationException("read only");
    }

    @Override
    public int delete(Uri uri, String selection, String[] selectionArgs) {
        throw new UnsupportedOperationException("read only");
    }

    @Override
    public int update(Uri uri, ContentValues values, String selection, String[] selectionArgs) {
        throw new UnsupportedOperationException("read only");
    }
}
