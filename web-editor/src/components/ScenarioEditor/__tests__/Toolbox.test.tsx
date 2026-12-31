import { render, screen, fireEvent } from '@testing-library/react';
import { describe, it, expect, vi } from 'vitest';
import { Toolbox } from '../Toolbox';
import type { Operation } from '../../../types/scenario';

const mockOperations: Operation[] = [
    {
        id: 'op1',
        name: 'Operation 1',
        category: 'ClassA',
        description: 'Docstring A',
        parameters: []
    },
    {
        id: 'op2',
        name: 'Operation 2',
        category: 'ClassA',
        description: 'Docstring B',
        parameters: []
    },
    {
        id: 'op3',
        name: 'Operation 3',
        category: 'ClassB',
        description: 'Docstring C',
        parameters: []
    }
];

describe('Toolbox', () => {
    const switchToToolboxTab = () => {
        fireEvent.click(screen.getByText('Toolbox'));
    };

    const getGroupHeader = (title: string) => screen.getByText(title).closest('button')!;

    it('renders correctly', () => {
        render(<Toolbox operations={mockOperations} />);
        switchToToolboxTab();
        expect(screen.getByText('ClassA')).toBeInTheDocument();
        expect(screen.getByText('ClassB')).toBeInTheDocument();
    });

    it('displays operations under groups', () => {
        render(<Toolbox operations={mockOperations} />);
        switchToToolboxTab();

        // Opening a group shows only its own operations
        fireEvent.click(getGroupHeader('ClassA'));
        expect(screen.getByText('Operation 1')).toBeVisible();
        expect(screen.getByText('Operation 2')).toBeVisible();
        expect(screen.queryByText('Operation 3')).not.toBeInTheDocument();

        // Groups expand independently of each other
        fireEvent.click(getGroupHeader('ClassB'));
        expect(screen.getByText('Operation 1')).toBeVisible();
        expect(screen.getByText('Operation 2')).toBeVisible();
        expect(screen.getByText('Operation 3')).toBeVisible();
    });

    it('collapses and expands groups', () => {
        render(<Toolbox operations={mockOperations} />);
        switchToToolboxTab();
        const groupHeader = getGroupHeader('ClassA');

        // Initially collapsed
        expect(screen.queryByText('Operation 1')).not.toBeInTheDocument();

        // Click to expand
        fireEvent.click(groupHeader);
        expect(screen.getByText('Operation 1')).toBeVisible();

        // Click to collapse
        fireEvent.click(groupHeader);
        expect(screen.queryByText('Operation 1')).not.toBeInTheDocument();

        // Click to expand again
        fireEvent.click(groupHeader);
        expect(screen.getByText('Operation 1')).toBeVisible();
    });

    it('sets data transfer on drag start', () => {
        render(<Toolbox operations={mockOperations} />);
        switchToToolboxTab();
        fireEvent.click(getGroupHeader('ClassA'));
        const operationItem = screen.getByText('Operation 1').closest('[role="button"]')!;
        expect(operationItem).toHaveAttribute('draggable', 'true');

        const dataTransfer = {
            setData: vi.fn(),
        };

        fireEvent.dragStart(operationItem, { dataTransfer });

        expect(dataTransfer.setData).toHaveBeenCalledWith('application/reactflow', 'Operation 1');
        expect(dataTransfer.setData).toHaveBeenCalledWith('application/reactflow/id', 'op1');
    });
});
