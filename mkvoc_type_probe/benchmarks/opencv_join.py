"""Combine completed file transactions from a second process running identical code."""
import argparse
from opencv_sites import connect, text_of, MAN

def merge(db,primary,shard):
    if primary==shard:raise ValueError('Distinct passes required')
    with db:
        db.execute('BEGIN IMMEDIATE')
        details=db.execute('SELECT digest,snapshot FROM passes WHERE name IN (?,?)',(primary,shard)).fetchall()
        if len(details)!=2 or details[0]!=details[1] or details[0][1]!=MAN['digest']:
            raise ValueError('Source or implementation differs')
        db.execute("""CREATE TABLE IF NOT EXISTS merged_files(pass TEXT,file INTEGER,source TEXT,
                       merged TEXT DEFAULT CURRENT_TIMESTAMP,PRIMARY KEY(pass,file)) WITHOUT ROWID""")
        files=db.execute("""SELECT f.id,f.path,f.sha,f.n,r.count FROM runs r JOIN files f ON f.id=r.file
                              WHERE r.pass=?""",(shard,)).fetchall()
        if not files:raise ValueError('No completed files in shard')
        for f,path,sha,n,rn in files:
            text_of(path,sha)
            actual=db.execute("""SELECT count(*) FROM sites s JOIN results r ON r.site=s.id AND r.pass=?
                                    WHERE s.file=?""",(shard,f)).fetchone()[0]
            if actual!=n or n!=rn:raise ValueError('Incomplete result for '+path)
            if db.execute('SELECT 1 FROM runs WHERE pass=? AND file=?',(primary,f)).fetchone():
                different=db.execute("""SELECT count(*) FROM sites s JOIN results a ON a.site=s.id AND a.pass=?
                    LEFT JOIN results b ON b.site=s.id AND b.pass=? WHERE s.file=? AND
                      (a.state IS NOT b.state OR a.targets IS NOT b.targets OR a.details IS NOT b.details)""",
                      (shard,primary,f)).fetchone()[0]
                if different:raise ValueError('Conflicting results for '+path)
                print('identical',path,n)
                continue
            db.execute("""INSERT INTO results SELECT ?,s.id,r.state,r.targets,r.details FROM sites s
                JOIN results r ON r.site=s.id AND r.pass=? WHERE s.file=?""",(primary,shard,f))
            db.execute('INSERT INTO runs SELECT ?,file,count,seconds,notes FROM runs WHERE pass=? AND file=?',
                       (primary,shard,f))
            db.execute('INSERT INTO merged_files(pass,file,source) VALUES(?,?,?)',(primary,f,shard))
            print('import',path,n)

if __name__=='__main__':
    cli=argparse.ArgumentParser()
    cli.add_argument('primary')
    cli.add_argument('shard')
    args=cli.parse_args()
    merge(connect(),args.primary,args.shard)
