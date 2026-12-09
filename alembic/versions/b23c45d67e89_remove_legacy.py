"""Remove obsolete email workflow tables and unused profile/order columns.

Downgrade restores empty schema only; deleted legacy records are not recoverable.
"""
from alembic import op
import sqlalchemy as sa
revision = 'b23c45d67e89'
down_revision = 'a12b34c56d78'
branch_labels = None
depends_on = None


def upgrade():
    for table in ('edits', 'messages', 'proposals', 'actions', 'claims', 'tickets'):
        op.drop_table(table)
    op.drop_index('ix_orders_email', table_name='orders')
    for column in ('email', 'return_received_date', 'refund_date', 'note'):
        op.drop_column('orders', column)
    op.drop_index('ix_customers_email', table_name='customers')
    for column in ('email', 'language', 'country'):
        op.drop_column('customers', column)

    # Prune unpublished synthetic scenarios, preserving any referenced by an active session.
    op.execute("DELETE FROM orders WHERE customer_id NOT IN ('C01','C02','C11','C16','C17') AND NOT EXISTS (SELECT 1 FROM chat_sessions s WHERE s.customer_id = orders.customer_id)")
    op.execute("DELETE FROM customers WHERE id NOT IN ('C01','C02','C11','C16','C17') AND NOT EXISTS (SELECT 1 FROM chat_sessions s WHERE s.customer_id = customers.id)")
    op.execute("DELETE FROM products WHERE NOT EXISTS (SELECT 1 FROM order_lines l WHERE l.sku = products.sku)")


def downgrade():
    op.add_column('customers', sa.Column('email', sa.String(320), nullable=True))
    op.execute("UPDATE customers SET email = id || '@example.invalid'")
    op.alter_column('customers', 'email', nullable=False)
    op.create_index('ix_customers_email', 'customers', ['email'], unique=True)
    op.add_column('customers', sa.Column('language', sa.String(8), server_default='en', nullable=False))
    op.add_column('customers', sa.Column('country', sa.String(2), server_default='DK', nullable=False))
    op.add_column('orders', sa.Column('email', sa.String(320), server_default='', nullable=False))
    op.create_index('ix_orders_email', 'orders', ['email'])
    op.add_column('orders', sa.Column('return_received_date', sa.Date(), nullable=True))
    op.add_column('orders', sa.Column('refund_date', sa.Date(), nullable=True))
    op.add_column('orders', sa.Column('note', sa.Text(), server_default='', nullable=False))
    op.execute('\nCREATE TABLE tickets (\n\tid VARCHAR(36) NOT NULL, \n\tsender VARCHAR(320) NOT NULL, \n\tsubject TEXT NOT NULL, \n\tbody TEXT NOT NULL, \n\tlanguage VARCHAR(8), \n\tclassification JSONB, \n\troute JSONB, \n\tsignals JSONB, \n\tdepartment VARCHAR(32) NOT NULL, \n\tpriority VARCHAR(16) NOT NULL, \n\tdue_at TIMESTAMP WITH TIME ZONE NOT NULL, \n\tstatus VARCHAR(20) NOT NULL, \n\tresolution_note TEXT, \n\ttrace_id VARCHAR(64), \n\tcreated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, \n\tupdated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, \n\tPRIMARY KEY (id)\n)\n\n')
    op.execute('CREATE INDEX ix_tickets_department ON tickets (department)')
    op.execute('CREATE INDEX ix_tickets_due_at ON tickets (due_at)')
    op.execute('CREATE INDEX ix_tickets_sender ON tickets (sender)')
    op.execute('CREATE INDEX ix_tickets_status ON tickets (status)')
    op.execute('\nCREATE TABLE actions (\n\tid SERIAL NOT NULL, \n\tidempotency_key VARCHAR(128) NOT NULL, \n\tticket_id VARCHAR(36) NOT NULL, \n\ttype VARCHAR(16) NOT NULL, \n\torder_id VARCHAR(16) NOT NULL, \n\tpayload JSONB NOT NULL, \n\texecuted_by VARCHAR(64) NOT NULL, \n\tcreated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, \n\tPRIMARY KEY (id), \n\tUNIQUE (idempotency_key)\n)\n\n')
    op.execute('CREATE INDEX ix_actions_ticket_id ON actions (ticket_id)')
    op.execute('\nCREATE TABLE edits (\n\tid SERIAL NOT NULL, \n\tticket_id VARCHAR(36) NOT NULL, \n\tbefore TEXT NOT NULL, \n\tafter TEXT NOT NULL, \n\teditor VARCHAR(64) NOT NULL, \n\tcreated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, \n\tPRIMARY KEY (id), \n\tFOREIGN KEY(ticket_id) REFERENCES tickets (id) ON DELETE CASCADE\n)\n\n')
    op.execute('CREATE INDEX ix_edits_ticket_id ON edits (ticket_id)')
    op.execute('\nCREATE TABLE messages (\n\tid SERIAL NOT NULL, \n\tticket_id VARCHAR(36) NOT NULL, \n\tdirection VARCHAR(8) NOT NULL, \n\tsender VARCHAR(320) NOT NULL, \n\trecipient VARCHAR(320) NOT NULL, \n\tsubject TEXT NOT NULL, \n\tbody TEXT NOT NULL, \n\tkind VARCHAR(16) NOT NULL, \n\tsent_by VARCHAR(64), \n\tcreated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, \n\tPRIMARY KEY (id), \n\tFOREIGN KEY(ticket_id) REFERENCES tickets (id) ON DELETE CASCADE\n)\n\n')
    op.execute('CREATE INDEX ix_messages_ticket_id ON messages (ticket_id)')
    op.execute('\nCREATE TABLE proposals (\n\tid SERIAL NOT NULL, \n\tticket_id VARCHAR(36) NOT NULL, \n\tactions JSONB NOT NULL, \n\treply TEXT NOT NULL, \n\tcitations JSONB NOT NULL, \n\topen_questions JSONB NOT NULL, \n\ttool_calls JSONB NOT NULL, \n\teligibilities JSONB NOT NULL, \n\tissues JSONB NOT NULL, \n\tapproval JSONB NOT NULL, \n\tapproval_level VARCHAR(16) NOT NULL, \n\tagent_response_id VARCHAR(64), \n\tcreated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, \n\tPRIMARY KEY (id), \n\tFOREIGN KEY(ticket_id) REFERENCES tickets (id) ON DELETE CASCADE\n)\n\n')
    op.execute('CREATE INDEX ix_proposals_approval_level ON proposals (approval_level)')
    op.execute('CREATE INDEX ix_proposals_ticket_id ON proposals (ticket_id)')
    op.execute('\nCREATE TABLE claims (\n\tid VARCHAR(16) NOT NULL, \n\torder_id VARCHAR(16) NOT NULL, \n\ttype VARCHAR(16) NOT NULL, \n\tdate DATE NOT NULL, \n\tPRIMARY KEY (id), \n\tFOREIGN KEY(order_id) REFERENCES orders (id)\n)\n\n')
    op.execute('CREATE INDEX ix_claims_order_id ON claims (order_id)')
